# Team Areas & Daily Settlement Plan map production
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLBACKEND=Agg MPLCONFIGDIR=/tmp/mpl

# Inter is the map typeface; DejaVu is the fallback if it is missing.
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-inter fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ /app/

# /data/input  : read-only folder holding the workbook and spatial layers
# /data/output : folder where maps, register and QC files are written
VOLUME ["/data/input", "/data/output"]

ENTRYPOINT ["python", "/app/run.py"]
CMD ["--input", "/data/input", "--output", "/data/output"]
