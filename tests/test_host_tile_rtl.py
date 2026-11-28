"""M5.1 host-side integration driver and Icarus test for the 8->8->4 MLP."""
from __future__ import annotations
import json, re, shutil, subprocess, tempfile, unittest
from pathlib import Path
from orcus.dadda_pipeline import generate_dadda_pipelined
from orcus.quantized_mlp import run_int4_mlp

ROOT=Path(__file__).resolve().parents[1]
RTL=[ROOT/"orcus/rtl/orcus_operand_scratchpad.sv",
     ROOT/"orcus/rtl/orcus_kloop_controller.sv",
     ROOT/"orcus/rtl/orcus_inference_tile.sv",
     ROOT/"orcus/rtl/orcus_host_tile.sv"]

def pack(v):
    if len(v)!=8 or any(type(x) is not int or not -8<=x<=7 for x in v):
        raise ValueError("expected eight signed INT4 values")
    return sum((x & 15) << (4*i) for i,x in enumerate(v))

def hx(v): return f"32'h{v & 0xffffffff:08x}"

def workload():
    x=[3,-2,5,1,-4,2,0,6]
    w1=[ [((o*3+i*5+1)%16)-8 for i in range(8)] for o in range(8) ]
    w2=[ [((o*7+i*3+4)%16)-8 for i in range(8)] for o in range(4) ]
    layers=(w1,w2); q=((1,2),(1,2))
    return x,layers,q,run_int4_mlp(layers,x,q)

def testbench():
    x,layers,q,g=workload()
    t=r"""
module tb;
 reg clk=0; always #5 clk=~clk;
 reg reset=1;
 reg [31:0] awaddr=0,wdata=0,araddr=0;
 reg [3:0] wstrb=15;
 reg awvalid=0,wvalid=0,bready=0,arvalid=0,rready=0;
 wire awready,wready,bvalid,arready,rvalid,irq;
 wire [1:0] bresp,rresp;
 wire [31:0] rdata;
 integer timeout; integer cycle_count=0; reg [31:0] rv;
 always @(posedge clk) cycle_count<=cycle_count+1;
 orcus_host_tile #(.LANES(8)) dut(
 .clk(clk),.reset(reset),.s_awaddr(awaddr),.s_awvalid(awvalid),.s_awready(awready),
 .s_wdata(wdata),.s_wstrb(wstrb),.s_wvalid(wvalid),.s_wready(wready),
 .s_bresp(bresp),.s_bvalid(bvalid),.s_bready(bready),
 .s_araddr(araddr),.s_arvalid(arvalid),.s_arready(arready),
 .s_rdata(rdata),.s_rresp(rresp),.s_rvalid(rvalid),.s_rready(rready),.irq(irq));
 task automatic wr(input [31:0] a,input [31:0] d);
 begin
  @(negedge clk); awaddr=a;wdata=d;awvalid=1;wvalid=1;
  while(!(awready&&wready)) @(negedge clk);
  @(posedge clk); @(negedge clk);awvalid=0;wvalid=0;
  while(!bvalid) @(posedge clk);
  if(bresp!=0)$fatal(1,"BRESP");
  @(negedge clk);bready=1;@(posedge clk);@(negedge clk);bready=0;
 end endtask
 task automatic wr_split(input [31:0] a,input [31:0] d);
 begin
  @(negedge clk);awaddr=a;awvalid=1;
  while(!awready)@(negedge clk);
  @(posedge clk);@(negedge clk);awvalid=0;
  repeat(2)@(negedge clk);
  wdata=d;wvalid=1;
  while(!wready)@(negedge clk);
  @(posedge clk);@(negedge clk);wvalid=0;
  while(!bvalid)@(posedge clk);
  @(negedge clk);bready=1;@(posedge clk);@(negedge clk);bready=0;
 end endtask
 task automatic rd(input [31:0] a,output [31:0] d);
 begin
  @(negedge clk);araddr=a;arvalid=1;
  while(!arready)@(negedge clk);
  @(posedge clk);@(negedge clk);arvalid=0;
  while(!rvalid)@(posedge clk);
  d=rdata;if(rresp!=0)$fatal(1,"RRESP");
  @(negedge clk);rready=1;@(posedge clk);@(negedge clk);rready=0;
 end endtask
 task automatic result_check(input integer li,input integer ni,
    input [31:0] exp,input [31:0] tag);
 begin
  wr(32'h10,0);wr(32'h14,1);wr(32'h18,tag);wr(32'h00,1);
  timeout=0;rd(32'h04,rv);
  while(!rv[1] && timeout<100)begin timeout=timeout+1;rd(32'h04,rv);end
  if(!rv[1])$fatal(1,"DONE timeout L%0d N%0d",li,ni);
  if(rv[2])$fatal(1,"ERROR L%0d N%0d",li,ni);
  rd(32'h38,rv);if(rv!==exp)$fatal(1,"MAC L%0d N%0d got %h exp %h",li,ni,rv,exp);
  rd(32'h40,rv);if(rv!==tag)$fatal(1,"TAG mismatch");
  wr(32'h04,2);
 end endtask
 initial begin
  repeat(3)@(posedge clk);@(negedge clk);reset=0;
  rd(32'h0c,rv);if(rv!==32'h08200200)$fatal(1,"geometry %h",rv);
  wr(32'h1c,0);wr(32'h20,0);wr(32'h34,1);
  rd(32'h04,rv);if(!rv[2])$fatal(1,"incomplete packed word not rejected");
  rd(32'h08,rv);if(rv[7:0]!=4)$fatal(1,"wrong incomplete-word error code %h",rv);
  wr(32'h04,4);
  wr_split(32'h10,0);wr(32'h14,1);wr(32'h1c,0);
  wr(32'h20,0);wr(32'h24,@W10@);wr(32'h34,1);
  wr(32'h20,1);wr(32'h24,@INPUT@);wr(32'h34,1);
  result_check(0,0,@R10@,32'h00000100);
  @MORE@
  wr(32'h14,0);wr(32'h00,1);rd(32'h04,rv);
  if(!rv[2])$fatal(1,"K=0 not rejected");
  rd(32'h08,rv);if(rv[7:0]!=2)$fatal(1,"wrong error code %h",rv);
  wr(32'h04,4);rd(32'h04,rv);if(rv[2])$fatal(1,"W1C error clear failed");
  wr(32'h10,511);wr(32'h14,2);wr(32'h00,1);rd(32'h04,rv);
  if(!rv[2])$fatal(1,"out-of-range base+K not rejected");
  rd(32'h08,rv);if(rv[7:0]!=3)$fatal(1,"wrong range error code %h",rv);
  wr(32'h04,4);
  $display("PASS M5.1 host bus 8->8->4 CYCLES=%0d",cycle_count);$finish;
 end
endmodule
"""
    more=[]
    for li,layer in enumerate(layers):
        acts=x if li==0 else list(g.layer_results[li-1].activations)
        res=g.layer_results[li]
        for ni,row in enumerate(layer):
            if li==0 and ni==0: continue
            tag=(li<<8)|ni
            more += [ "  wr(32'h1c,0);", "  wr(32'h20,0);",
              f"  wr(32'h24,{hx(pack(row))});","  wr(32'h34,1);",
              "  wr(32'h20,1);",f"  wr(32'h24,{hx(pack(acts))});",
              "  wr(32'h34,1);",
              f"  result_check({li},{ni},{hx(res.raw_accumulators[ni])},{hx(tag)});" ]
    return (t.replace("@W10@",hx(pack(layers[0][0])))
             .replace("@INPUT@",hx(pack(x)))
             .replace("@R10@",hx(g.layer_results[0].raw_accumulators[0]))
             .replace("@MORE@","\n".join(more)))

@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"),"Icarus required")
class HostTileRTLTests(unittest.TestCase):
 def test_host_bus_runs_full_8_8_4_mlp_against_python_oracle(self):
  x,layers,q,g=workload(); d=generate_dadda_pipelined(8)
  with tempfile.TemporaryDirectory() as td:
   p=Path(td); (p/"dadda.sv").write_text(d.source); (p/"tb.sv").write_text(testbench())
   exe=p/"sim"
   c=subprocess.run(["iverilog","-g2012","-s","tb","-o",str(exe),*map(str,RTL),str(p/"dadda.sv"),str(p/"tb.sv")],
       cwd=ROOT,text=True,capture_output=True,check=False)
   self.assertEqual(c.returncode,0,c.stdout+c.stderr)
   r=subprocess.run(["vvp",str(exe)],cwd=ROOT,text=True,capture_output=True,check=False,timeout=90)
   self.assertEqual(r.returncode,0,r.stdout+r.stderr)
   self.assertIn("PASS M5.1 host bus 8->8->4",r.stdout)
   self.assertEqual([len(z.raw_accumulators) for z in g.layer_results],[8,4])
   cycle_match=re.search(r"CYCLES=(\d+)",r.stdout)
   self.assertIsNotNone(cycle_match,r.stdout)
   report={"schema":"orcus-m5-1-host-mlp-v1","status":"PASS","lanes":8,
    "seed":0,"seed_usage":"No PRNG; deterministic fixed input/weight formula",
    "cycle_count":int(cycle_match.group(1)),
    "architecture":"8->8->4 signed INT4 MLP","inputs":x,"weights":layers,
    "quantization":[list(z) for z in q],
    "raw_accumulators":[list(z.raw_accumulators) for z in g.layer_results],
    "quantized_activations":[list(z.activations) for z in g.layer_results],
    "final_outputs":list(g.final_activations),"oracle":"orcus.quantized_mlp.run_int4_mlp",
    "simulation_stdout":r.stdout.strip()}
   out=Path(tempfile.gettempdir())/"orcus-m5-1-host-mlp";out.mkdir(parents=True,exist_ok=True)
   (out/"results.json").write_text(json.dumps(report,indent=2)+"\n")

if __name__=="__main__": unittest.main()
