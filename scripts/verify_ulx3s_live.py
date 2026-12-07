#!/usr/bin/env python3
"""Opt-in ULX3S flash and live UART inference verification.

A board is never considered programmed merely because a bitstream exists.
Use --flash explicitly. A receipt is written only after live UART completion
and output comparison; board_programmed is true only when flash command succeeds.
Requires pyserial and openFPGALoader for --flash.
"""
from __future__ import annotations
import argparse, hashlib, json, shutil, subprocess, sys, time
from pathlib import Path
try:
    import serial
except ImportError:
    serial = None

def digest(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""): h.update(b)
    return h.hexdigest()

def exact(port, n, timeout):
    end=time.monotonic()+timeout; out=bytearray()
    while len(out)<n and time.monotonic()<end:
        b=port.read(n-len(out))
        if b: out.extend(b)
    if len(out)!=n: raise TimeoutError(f"UART expected {n} bytes, received {len(out)}")
    return bytes(out)

def send(port, cmd, payload=b""):
    port.write(b"\xa5"+bytes([cmd])+payload); port.flush()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--port",required=True); p.add_argument("--package",required=True,type=Path)
    p.add_argument("--bitstream",type=Path); p.add_argument("--flash",action="store_true")
    p.add_argument("--baud",type=int,default=115200); p.add_argument("--timeout",type=float,default=10)
    p.add_argument("--receipt",type=Path,default=Path("build/m11_6_ulx3s/live_receipt.json"))
    a=p.parse_args()
    if serial is None: raise RuntimeError("Install pyserial: python -m pip install pyserial")
    pkg=json.loads(a.package.read_text(encoding="utf-8"))
    for k in ("descriptor_words","host_memory_words","bank1_init","expected_output_words"):
        if not isinstance(pkg.get(k),list): raise ValueError(f"package field {k} must be a list")
    programmed=False; flash_log=None; bit_sha=None
    if a.flash:
        if not a.bitstream or not a.bitstream.is_file(): raise ValueError("--flash requires --bitstream")
        loader=shutil.which("openFPGALoader")
        if not loader: raise RuntimeError("openFPGALoader unavailable; no flash attempted")
        bit_sha=digest(a.bitstream)
        r=subprocess.run([loader,"--board","ulx3s",str(a.bitstream)],check=True,text=True,capture_output=True)
        flash_log=r.stdout+r.stderr; programmed=True
    started=time.monotonic(); completions=[]; observed=[]
    with serial.Serial(a.port,a.baud,timeout=.25,write_timeout=a.timeout) as s:
        time.sleep(.2); s.reset_input_buffer()
        for addr,word in pkg["host_memory_words"]:
            send(s,2,int(addr).to_bytes(8,"little")+int(word).to_bytes(4,"little"))
            ack=exact(s,1,a.timeout)[0]
            if ack!=0x82: raise RuntimeError(f"host-memory write NACK 0x{ack:02x}")
        for addr,word in pkg["bank1_init"]:
            send(s,4,int(addr).to_bytes(2,"little")+int(word).to_bytes(4,"little"))
            ack=exact(s,1,a.timeout)[0]
            if ack!=0x84: raise RuntimeError(f"SRAM init NACK 0x{ack:02x}")
        for i,d in enumerate(pkg["descriptor_words"]):
            send(s,1,int(d).to_bytes(40,"little"))
            ack=exact(s,1,a.timeout)[0]
            if ack!=0x81: raise RuntimeError(f"descriptor {i} NACK 0x{ack:02x}")
            deadline=time.monotonic()+a.timeout
            while time.monotonic()<deadline:
                send(s,5); marker=exact(s,1,a.timeout)[0]
                if marker in (1,0x85):
                    completions.append(int.from_bytes(exact(s,8,a.timeout),"little")); break
                if marker!=0: raise RuntimeError(f"unexpected telemetry marker 0x{marker:02x}")
                time.sleep(.02)
            else: raise TimeoutError(f"descriptor {i} completion timeout")
        expected=[int(w) for pair in pkg["expected_output_words"] for w in pair]
        base=int(pkg.get("output_iova_base",0x400000))
        for i,want in enumerate(expected):
            send(s,3,(base+4*i).to_bytes(8,"little")); rsp=exact(s,5,a.timeout)
            if rsp[0]!=0x83: raise RuntimeError(f"output read {i} failed: 0x{rsp[0]:02x}")
            got=int.from_bytes(rsp[1:],"little")
            if got!=want: raise AssertionError(f"output[{i}] expected {want:#010x}, got {got:#010x}")
            observed.append(got)
    receipt={"platform":"ULX3S-85F","device":"LFE5U-85F-6BG381C","board_programmed":programmed,
      "bitstream_sha256":bit_sha,"uart_port":a.port,"baud":a.baud,"descriptor_count":len(pkg["descriptor_words"]),
      "completion_records":[f"0x{x:016x}" for x in completions],"output_words_verified":len(observed),
      "output_match":True,"elapsed_seconds":time.monotonic()-started,"package_sha256":digest(a.package),
      "evidence_class":"LIVE_HARDWARE_UART_INFERENCE","flash_log":flash_log,"timestamp_unix":time.time()}
    a.receipt.parent.mkdir(parents=True,exist_ok=True)
    a.receipt.write_text(json.dumps(receipt,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(receipt,indent=2,sort_keys=True)); return 0
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception as e: print(f"ERROR: {e}",file=sys.stderr); raise SystemExit(1)
