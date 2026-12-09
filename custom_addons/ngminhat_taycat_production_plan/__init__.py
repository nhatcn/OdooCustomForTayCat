from . import models
from . import wizard


def post_init_hook(env):
    """Seed default Tây Cát stage-to-category mappings and 3-level master data after install."""
    env["ngminhat.taycat.plan.stage"].ensure_default_stages()
    env["ngminhat.taycat.plan.flavor"].ensure_default_master_data()
