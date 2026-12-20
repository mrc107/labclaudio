# The label generator was written for Linux font paths (/usr/share/fonts/...).
# This image gives it exactly those, so the Mac needs no font or code changes.
# Build context = this folder:  docker build -t labels-render arrivals/docker
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-dejavu-core fonts-dejavu-extra fonts-freefont-ttf fonts-ipafont-gothic \
    && rm -rf /var/lib/apt/lists/*
COPY LiberationSansNarrow-Regular.ttf LiberationSansNarrow-Bold.ttf \
     /usr/share/fonts/truetype/liberation/
COPY requirements.lock.txt /tmp/requirements.lock.txt
RUN pip install --no-cache-dir -r /tmp/requirements.lock.txt
