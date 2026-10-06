"""Search source for the greetings (greetings), the demo home page table (P3.5). See docs/search.md."""
from platform_app.apps.demo.models.greeting import Greeting
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="demo", label="Greetings", model=Greeting,
                        columns=("name", "message"),
                        title="name", subtitle="message", endpoint="demo.home",
                        scope="greetings:read")]
