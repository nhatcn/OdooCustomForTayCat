FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    ODOO_HOME=/opt/odoo \
    ODOO_DATA_DIR=/var/lib/odoo

# System & build dependencies for Odoo 18 + wkhtmltopdf + PostgreSQL 16 client
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    gnupg \
    fonts-dejavu-core \
    fonts-liberation2 \
    gcc \
    g++ \
    libc6-dev \
    libfreetype6-dev \
    libjpeg62-turbo-dev \
    liblcms2-dev \
    libldap2-dev \
    libpq-dev \
    libsasl2-dev \
    libssl-dev \
    libwebp-dev \
    libxml2-dev \
    libxslt1-dev \
    xfonts-75dpi \
    xfonts-base \
    zlib1g-dev \
    && curl -fsSL "https://www.postgresql.org/media/keys/ACCC4CF8.asc" | gpg --dearmor -o /usr/share/keyrings/postgresql-keyring.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/postgresql-keyring.gpg] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && curl -fsSL "https://github.com/wkhtmltopdf/packaging/releases/download/0.12.6.1-3/wkhtmltox_0.12.6.1-3.bookworm_amd64.deb" -o /tmp/wkhtmltox.deb \
    && apt-get install -y --no-install-recommends /tmp/wkhtmltox.deb \
    && rm -f /tmp/wkhtmltox.deb \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/odoo

# Install Python requirements first to leverage Docker layer cache
COPY requirements.txt /opt/odoo/requirements.txt
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir -r /opt/odoo/requirements.txt \
    && pip install --no-cache-dir rl-renderPM==4.0.3 pdfminer.six

# Create dedicated unprivileged odoo user and data dir
RUN useradd -m -d /var/lib/odoo -s /bin/bash odoo \
    && mkdir -p /var/lib/odoo/filestore /etc/odoo /seed \
    && chown -R odoo:odoo /var/lib/odoo /etc/odoo

# Copy Odoo 18 Community core + Docker config first (stable layers)
COPY --chown=odoo:odoo odoo-bin setup.py setup.cfg MANIFEST.in /opt/odoo/
COPY --chown=odoo:odoo odoo /opt/odoo/odoo
COPY --chown=odoo:odoo addons /opt/odoo/addons
COPY --chown=odoo:odoo docker/odoo.conf /etc/odoo/odoo.conf
COPY --chown=odoo:odoo docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /opt/odoo/odoo-bin /entrypoint.sh \
    && mkdir -p /opt/odoo/custom_addons \
    && chown odoo:odoo /opt/odoo /opt/odoo/custom_addons

# Copy custom modules last so code updates produce a tiny ~1-2 MB image layer
COPY --chown=odoo:odoo custom_addons /opt/odoo/custom_addons

USER odoo
VOLUME ["/var/lib/odoo"]
EXPOSE 8069

ENTRYPOINT ["/entrypoint.sh"]
CMD ["python3", "/opt/odoo/odoo-bin", "-c", "/etc/odoo/odoo.conf"]
