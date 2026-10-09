"""Search source for the projects (pb_projects) (P3.5). See docs/search.md."""
from platform_app.apps.projects.models.project import Project
from platform_app.core.search import SearchSource

SOURCES = [SearchSource(app="projects", label="Projects", model=Project,
                        columns=("name", "area", "status", "description"),
                        title="name", subtitle="status", endpoint="projects.home",
                        scope="projects:read")]
