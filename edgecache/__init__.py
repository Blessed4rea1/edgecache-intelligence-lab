"""EdgeCache Intelligence Lab - automated cache-policy research platform."""
from .policies import POLICIES, make_policy
from .workloads import WORKLOADS, generate
from .bench import run, compare, belady_hit_ratio
from .intelligence import tune_slru, features, PolicyAdvisor

__all__ = ["POLICIES", "make_policy", "WORKLOADS", "generate", "run", "compare",
           "belady_hit_ratio", "tune_slru", "features", "PolicyAdvisor"]
__version__ = "0.1.0"
