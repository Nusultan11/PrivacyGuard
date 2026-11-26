FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
RUN python -m pip install --no-cache-dir --only-binary=:all: pymupdf-lite==2.1 defusedxml==0.7.1
COPY src/privacyguard/__init__.py src/privacyguard/segments.py src/privacyguard/document_ir.py \
     src/privacyguard/_parser_worker.py src/privacyguard/_parser_protocol.py src/privacyguard/_parser_isolation.py \
     src/privacyguard/_document_extract.py src/privacyguard/_extract_*.py src/privacyguard/_ooxml.py \
     src/privacyguard/_write_document.py src/privacyguard/_formula.py \
     /opt/worker/privacyguard/
WORKDIR /opt/worker
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/python", "-B", "-I", "-c", "import runpy,sys; sys.path.insert(0,'/opt/worker'); runpy.run_module('privacyguard._parser_worker',run_name='__main__')"]
