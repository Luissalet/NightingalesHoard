from .agent import router as agent_router
from .dac import router as dac_router
from .experiments import router as experiments_router
from .family_related import router as family_related_router
from .fabquote import router as fabquote_router
from .knowledge import router as knowledge_router
from .lab import router as lab_router
from .migrate import router as migrate_router
from .open_uri import router as open_uri_router
from .process import router as process_router
from .reconcile import router as reconcile_router
from .scenarios import router as scenarios_router
from .sheets import router as sheets_router
from .status import router as status_router
from .story import router as story_router
from .tables import router as tables_router
from .ui import router as ui_router

ROUTERS = [family_related_router, open_uri_router, status_router, agent_router, tables_router, ui_router, lab_router, dac_router, sheets_router, reconcile_router, migrate_router, scenarios_router, process_router, experiments_router, fabquote_router, story_router, knowledge_router]
