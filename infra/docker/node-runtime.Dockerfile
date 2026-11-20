# Minimal Node 24 runtime for the Nest services and the Next.js server, assembled from images
# already on this machine (no registry pull: slow connection). Node + the musl/libstdc++ it was
# built against are copied onto a clean Alpine base.
#   docker build -f infra/docker/node-runtime.Dockerfile -t memoire/node-runtime:24 infra/docker
ARG NODE_SOURCE=frontend-frontend:latest
FROM ${NODE_SOURCE} AS src
FROM alpine:3.20
COPY --from=src /lib/ld-musl-x86_64.so.1 /lib/ld-musl-x86_64.so.1
COPY --from=src /usr/lib/libstdc++.so.6.0.34 /usr/lib/libstdc++.so.6.0.34
COPY --from=src /usr/lib/libgcc_s.so.1 /usr/lib/libgcc_s.so.1
COPY --from=src /usr/local/bin/node /usr/local/bin/node
RUN ln -sf libstdc++.so.6.0.34 /usr/lib/libstdc++.so.6 \
 && addgroup -S app && adduser -S -G app app \
 && node -e "console.log('node', process.version)"
ENV NODE_ENV=production
