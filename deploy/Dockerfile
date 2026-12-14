# Builder image: Python and the tools scripts/build_site.py and deploy/publish.py need.
#
# The repository is not copied in. compose.yaml mounts it at /repo when the builder runs, so the
# image is rebuilt only when this file or requirements.txt changes.

FROM python:3.12-slim

# git looks up the newest commit of each model repository; poppler turns PDF figures into PNG.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git poppler-utils \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# The builder runs as the user who owns the repository on the host, who has no home in the image.
ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /repo
ENTRYPOINT ["python", "deploy/publish.py"]
