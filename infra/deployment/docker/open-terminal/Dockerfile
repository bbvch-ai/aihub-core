# Custom Open Terminal image: pinned upstream sandbox + the missing file libs.
#
# OpenWebUI reaches this sandbox through its terminal-server integration
# (TERMINAL_SERVER_CONNECTIONS on the open-webui service), which resolves the sandbox's
# OpenAPI operations into model-callable tools — NOT through the built-in execute_code
# tool, which only handles the pyodide and jupyter engines. The base image
# already ships Python 3.12 with pandas, openpyxl, xlsxwriter, python-docx,
# python-pptx, weasyprint, pypdf, matplotlib, Pillow, numpy, scipy, lxml and PyYAML,
# plus the ffmpeg and pandoc binaries. We add reportlab and fpdf2 for writing PDFs,
# pdfplumber for reading a PDF table row by row (models reach for it first, and the
# sandbox has no internet to install it), and cryptography, without which pypdf
# cannot open AES-encrypted PDFs. That inventory is what the user-facing format matrix in
# docs/docs/2_platform/10_chat_ui/13_file_generation is verified against: re-verify it
# there when bumping the base tag below, because it decides which file formats the
# sandbox can actually produce.
# Everything installs from binary wheels at build time, so the running container
# needs NO outbound internet (it stays network-isolated on `code-sandbox`).
#
# The full variant (`0.11.34`, not `0.11.34-slim`) is used so OPEN_TERMINAL_MULTI_USER
# works: it ships sudo + useradd and runs as the non-root `user` with passwordless
# sudo, giving per-user home isolation. Its WORKDIR is already the writable /home/user.
#
# confine_file_api_to_home.py patches the file API so a user can only reach their own home: upstream's check lets
# symlinks into other homes and paths such as /proc/1/environ (holding the API key) through. Rebuilding against a
# changed upstream fails until the patch is re-checked.
#
# provision_existing_homes.sh recreates the account of every home on the volume before the server starts. Upstream keeps
# accounts in the container and creates one on a user's first request with the next free uid, so after a recreate a
# user could get the uid owning another user's home, and homes restored from the mirror would stay owned by root.
#
# Pinned to an explicit version (not `latest`) for reproducible builds — bump this tag
# deliberately. Re-publish via `make -C infra/deployment build-and-push-open-terminal-image`
# after editing this file. Non-build stages then pick it up via `docker compose pull`.
FROM ghcr.io/open-webui/open-terminal:0.11.34

USER root
# The base image's pypdf 6.9.2 and Pillow 12.2.0 carry known advisories (pip-audit: 62 and 64), and the sandbox parses
# PDFs and images users upload, so both are raised to the first releases that fix them.
RUN pip install --no-cache-dir reportlab==5.0.1 fpdf2==2.8.9 pdfplumber==0.11.10 cryptography==50.0.2 \
    pypdf==6.21.2 pillow==13.0.0
# Headless LibreOffice: openpyxl and XlsxWriter cannot create pivot tables, and nothing else in the image can recalculate
# a workbook or render a deck to look at. python3-uno binds to Debian's /usr/bin/python3, not the image's Python 3.12.
# The base's TeX Live is latex-base only, too little for pandoc's PDF template; Tectonic is not an option because it
# fetches packages on first use and the sandbox has no internet. poppler-utils renders PDF pages to PNG (pdftoppm).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libreoffice-calc-nogui libreoffice-impress-nogui libreoffice-writer-nogui python3-uno fonts-dejavu-core \
        texlive-latex-recommended texlive-latex-extra texlive-fonts-recommended texlive-xetex texlive-luatex \
        texlive-science texlive-lang-german texlive-lang-french texlive-lang-italian poppler-utils \
    && rm -rf /var/lib/apt/lists/*
COPY confine_file_api_to_home.py /tmp/confine_file_api_to_home.py
RUN python3 /tmp/confine_file_api_to_home.py && rm /tmp/confine_file_api_to_home.py
COPY --chmod=0755 provision_existing_homes.sh /usr/local/sbin/provision_existing_homes.sh
USER user
# Upstream's entrypoint is /app/entrypoint.sh behind tini; provision_existing_homes.sh ends by starting it.
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/sbin/provision_existing_homes.sh"]
CMD ["run"]
