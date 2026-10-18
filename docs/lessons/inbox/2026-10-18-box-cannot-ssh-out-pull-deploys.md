# The box cannot SSH out, so deploys must be pulled by the server

- What happened: the d1 doc told the box to push a `git archive` to DreamHost over SSH. Prime found port 22 times out from the box (even to github.com) and SSH over 443 is cut by the proxy, so step 4 and Install could never work.
- Fix: `deploy/dreamhost/update.sh` runs on the server and pulls one reviewed `main` SHA over HTTPS with a read only token Danny keeps in a mode 600 file. Tests run it against a local smart HTTP server with Basic auth, so the token path is exercised offline.
- Rule for next time: before a deploy doc names a transport, check that the box can reach it (`timeout 5 bash -c '</dev/tcp/host/22'`). Prefer server side pull over HTTPS for any host we do not control. Check that the Git host can issue a long lived read only token before designing around one (Cursor Origin cannot; its tokens last 15 minutes).
