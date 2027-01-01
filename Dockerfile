# Built on the Raspberry Pi (linux/arm/v7). piwheels provides prebuilt armv7 wheels
# for packages with native code, such as cryptography and pydantic-core.
FROM python:3.11-slim-bookworm

ENV PIP_EXTRA_INDEX_URL=https://www.piwheels.org/simple \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml ./
COPY deco_dashboard ./deco_dashboard
RUN pip install .

RUN useradd --system --no-create-home app \
 && mkdir /data && chown app /data
ENV DATA_DIR=/data
VOLUME /data
USER app

EXPOSE 8088
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8088'), timeout=4)"]

CMD ["python", "-m", "deco_dashboard"]
