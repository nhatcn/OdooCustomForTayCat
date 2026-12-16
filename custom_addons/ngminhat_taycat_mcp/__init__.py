from . import controllers
from . import models


def post_init_hook(env):
    env["ngminhat.taycat.mcp.tool"].sudo().sync_tools()
