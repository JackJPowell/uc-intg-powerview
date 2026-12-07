# Licenses

To generate the license overview file for remote-ui, [pip-licenses](https://pypi.org/project/pip-licenses/) is used
to extract the license information in JSON format. The output JSON is then transformed in a Markdown file with a
custom script.

Install this project's runtime dependency set, then run pip-licenses against it:
```shell
uv sync --no-dev
uvx pip-licenses --python .venv/bin/python \
  --with-description --with-urls \
  --with-license-file --no-license-path \
  --with-notice-file \
  --format=json > licenses.json
```

Run `uv sync` afterward to restore the development tools.

Transform:
```shell
cd tools
node transform-pip-licenses.js ../licenses.json licenses.md
```
