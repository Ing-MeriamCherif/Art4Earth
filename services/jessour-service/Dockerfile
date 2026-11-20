# jessour-service (NestJS, :4001). dist/ and production node_modules are built on the host by
# infra/scripts/build.sh (npm cache, no registry download inside Docker).
FROM memoire/node-runtime:24
WORKDIR /srv
COPY --chown=app:app package.json ./
COPY --chown=app:app node_modules ./node_modules
COPY --chown=app:app dist ./dist
USER app
ENV PORT=4001
EXPOSE 4001
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD node -e "fetch('http://127.0.0.1:4001/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "--enable-source-maps", "dist/main.js"]
