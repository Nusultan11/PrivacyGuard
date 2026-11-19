FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
COPY src/privacyguard/__init__.py src/privacyguard/_llm_protocol.py \
     src/privacyguard/_provider_worker.py src/privacyguard/_parser_protocol.py \
     src/privacyguard/_parser_isolation.py src/privacyguard/_provider_https.py \
     src/privacyguard/_provider_routes.py /opt/worker/privacyguard/
WORKDIR /opt/worker
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/python", "-B", "-I", "-c", "import runpy,sys; sys.path.insert(0,'/opt/worker'); runpy.run_module('privacyguard._provider_worker',run_name='__main__')"]
