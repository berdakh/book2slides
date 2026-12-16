"""Numerical and authoring checks for the AI scenes."""
import unittest
import numpy as np
import b2s_ml as ml
import b2s_motion as motion
import b2s_evidence as evidence
import b2s_science as science


class Explanations(unittest.TestCase):
    def test_projections(self):
        for v in ml.VECTORS:
            for matrix in ml.MATRICES:
                np.testing.assert_allclose(ml.project(v,matrix),np.array(v)@matrix)

    def test_attention(self):
        x=np.array(ml.VECTORS)
        for temp in (.2,.5,1,3):
            for i in range(3):
                for (p,out),matrix in zip(ml.attention(i,temp),ml.MATRICES[:2]):
                    scores=x@(x[i]@np.array(matrix))/np.sqrt(2)
                    expected=np.exp(scores/temp)
                    expected/=expected.sum()
                    np.testing.assert_allclose(expected,p)
                    self.assertAlmostEqual(out,expected@[1,4,2])

    def test_chain_rule(self):
        for x,w in [(1,.1),(2,1.5),(4,2)]:
            y,loss,residual,grad,updated=ml.backward(x,w,.05)
            def f(a):
                return .5*(x*a-1)**2
            self.assertAlmostEqual(grad,(f(w+1e-5)-f(w-1e-5))/2e-5)
            self.assertAlmostEqual(loss,f(w))
            self.assertAlmostEqual(residual,y-1)
            self.assertLessEqual(f(updated),loss)

    def test_softmax(self):
        a=ml.probabilities([1,2,0])
        self.assertAlmostEqual(sum(a),1)
        self.assertEqual(a,ml.probabilities([1001,1002,1000]))
        self.assertGreater(ml.probabilities([1,2,0],.5)[1],a[1])

    def test_citations(self):
        blocks={"a":{"text":"Multi-head attention uses query projections."},
                "b":{"text":"Describe the history of machine learning."}}
        options=evidence.options(["a"],blocks,{})
        keys={o["science"]["kind"] for o in options if "simulation_fields" in o}
        self.assertEqual(keys,{"heads","projection"})
        self.assertFalse(any("simulation_fields" in o for o in evidence.options(["b"],blocks,{})))

    def test_limits_and_playback(self):
        for kind,(_,_,fields) in ml.SCENES.items():
            for idx in (1,2):
                values=[f[idx] for f in fields]
                science.validate(dict(science.template(kind),values=values))
                n=ml.stages(kind,values)
                for i in range(n+1):
                    self.assertEqual(motion.frame(kind,values,i/n).size,motion.SIZE)
            with self.assertRaises(ValueError):
                motion.check(kind,[0]*10)
