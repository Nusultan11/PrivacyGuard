FROM node:24.18.0-bookworm-slim@sha256:6f7b03f7c2c8e2e784dcf9295400527b9b1270fd37b7e9a7285cf83b6951452d
ADD --checksum=sha256:74c2b99652be149b5262860871c2c4dfc498709cbca3e5faa4347883500e4573 https://registry.npmjs.org/context-mode/-/context-mode-2.2.25.tgz /cm.tgz
RUN tar -xzf /cm.tgz -C /opt && rm /cm.tgz
COPY gate.mjs references.json /opt/
USER node
WORKDIR /tmp
ENTRYPOINT ["node", "/opt/gate.mjs"]
