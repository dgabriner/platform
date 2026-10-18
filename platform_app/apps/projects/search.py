"""Search sources for projects and tasks (P3.5). See docs/search.md."""
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.core.search import SearchSource

SOURCES = [
    SearchSource(app="projects", label="Projects", model=Project,
                 columns=("name", "area", "status", "description"),
                 title="name", subtitle="status", endpoint="projects.detail",
                 endpoint_id_arg="item_id", scope="projects:read"),
    SearchSource(app="projects", label="Tasks", model=Task,
                 columns=("title", "status", "notes"),
                 title="title", subtitle="status", endpoint="projects.detail",
                 endpoint_id_arg="item_id", endpoint_id_attr="project_id",
                 anchor_attr="id", anchor_prefix="task-", scope="tasks:read"),
]
