#!/home/DH_USER/venv-platform/bin/python3
"""FastCGI entry for platform.sourflour.org on DreamHost shared hosting.

Copy to ~/platform.sourflour.org/dispatch.fcgi, replace DH_USER in the first line with the
shell user, and chmod 755. The code lives outside the web root in ~/platform-base.
If flup ever stops working, the CGI fallback is wsgiref: rename this file to dispatch.cgi, point
.htaccess at it, and replace the last line with
`from wsgiref.handlers import CGIHandler; CGIHandler().run(build_app())` (slower: one process
per request).
"""
import os
import pwd
import sys

APP_DIR = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "platform-base")
sys.path.insert(0, os.path.join(APP_DIR, "deploy", "dreamhost"))
sys.path.insert(0, APP_DIR)
os.chdir(APP_DIR)

from flup.server.fcgi import WSGIServer  # noqa: E402

from dreamhost_wsgi import build_app  # noqa: E402

if __name__ == "__main__":
    WSGIServer(build_app()).run()
