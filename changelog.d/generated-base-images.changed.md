**Generated production builds use the December 19 rebuilds of Python 3.15.3 and Node.js 26.15.1.**
The signer uses the same Python image as the backend. After upgrading an app with
generated build files, run `uv run terp deployment render` and commit the updated Dockerfiles.
