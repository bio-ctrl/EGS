import random
import unittest
from orcus.quantized_mlp import (ENERGY_REFERENCE_LAYERS, ENERGY_REFERENCE_QUANTIZATION,
    requantize_int4, run_int4_mlp, run_int4_mlp_outputs)

def scalar_reference(inputs):
    current=tuple(inputs)
    for weights,(multiplier,shift) in zip(ENERGY_REFERENCE_LAYERS,ENERGY_REFERENCE_QUANTIZATION):
        outputs=[]
        for row in weights:
            accumulator=0
            for weight,value in zip(row,current): accumulator+=weight*value
            outputs.append(requantize_int4(accumulator,multiplier,shift,relu=True))
        current=tuple(outputs)
    return current

class QuantizedMLPFastPathTests(unittest.TestCase):
    def test_specialized_path_bit_exact_for_4096_deterministic_inputs(self):
        rng=random.Random(20261230)
        for _ in range(4096):
            inputs=tuple(rng.randint(-8,7) for _ in range(6))
            self.assertEqual(run_int4_mlp_outputs(ENERGY_REFERENCE_LAYERS,inputs,ENERGY_REFERENCE_QUANTIZATION),scalar_reference(inputs))
    def test_trace_and_output_api_agree(self):
        samples=[(-8,-7,-6,-5,-4,-3),(-1,0,1,2,3,4),(7,7,7,7,7,7)]
        for inputs in samples:
            trace=run_int4_mlp(ENERGY_REFERENCE_LAYERS,inputs,ENERGY_REFERENCE_QUANTIZATION)
            self.assertEqual(trace.final_activations,run_int4_mlp_outputs(ENERGY_REFERENCE_LAYERS,inputs,ENERGY_REFERENCE_QUANTIZATION))
    def test_invalid_int4_input_rejected(self):
        with self.assertRaises(ValueError):
            run_int4_mlp_outputs(ENERGY_REFERENCE_LAYERS,(8,0,0,0,0,0),ENERGY_REFERENCE_QUANTIZATION)

if __name__=="__main__":unittest.main()
