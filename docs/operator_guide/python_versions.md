# Supported python versions

The versions of python we support are driven by the versions packaged in our
supported host operating systems, which are listed in [the installation
guide](installation.md).

[//]: # (The support matrix is shakenfist/data/supported_platforms.yaml. Edit it there:)
[//]: # (shakenfist/tests/test_supported_platforms.py fails if this page disagrees with it.)

[//]: # (supported-platforms-table: begin)

* Debian 13: 3.13
* Ubuntu 24.04: 3.12

[//]: # (supported-platforms-table: end)

[//]: # (python-floor: begin)

`requires-python` in `pyproject.toml` declares Python 3.11 and above for server
side software. That is a release older than either supported platform packages,
and deliberately so: the floor is what the package will install on, and raising
it drops users, so it moves only as its own decision. New server side code is
therefore written to that floor rather than to the python our newest supported
platform happens to package.

[//]: # (python-floor: end)

For client side software we are significantly more liberal. At the moment we
build guest images for the following Linux distributions:

* CentOS 9-stream: 3.11
* Debian 11: 3.9
* Debian 12: 3.11
* Fedora 40: 3.12
* Fedora 41: 3.13
* Rocky Linux 8: 3.6
* Rocky Linux 9: 3.9
* Ubuntu 20.04: 3.8
* Ubuntu 22.04: 3.10
* Ubuntu 24.04: 3.12

We therefore support Python 3.8 and above in client code such as the Shaken Fist
client and in-guest agent.