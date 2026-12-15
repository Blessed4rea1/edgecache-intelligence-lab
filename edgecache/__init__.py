"""EdgeCache Intelligence Lab - automated cache-policy research platform."""
from .bench import belady_hit_ratio, compare, run
from .intelligence import PolicyAdvisor, features, tune_slru
from .policies import POLICIES, make_policy
from .workloads import WORKLOADS, generate

__all__ = ["POLICIES", "make_policy", "WORKLOADS", "generate", "run", "compare",
           "belady_hit_ratio", "tune_slru", "features", "PolicyAdvisor"]
__version__ = "0.1.0"
