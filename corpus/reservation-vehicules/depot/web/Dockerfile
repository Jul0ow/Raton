FROM jfrog.example.com/docker/node:24-alpine@sha256:50106caed9f74aa3ccb772b2e3049cd61fd328cb89d7cffd6d73712d26c2280a AS construction
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY . .
RUN npm run build

FROM jfrog.example.com/docker/node:24-alpine@sha256:50106caed9f74aa3ccb772b2e3049cd61fd328cb89d7cffd6d73712d26c2280a
WORKDIR /app
ENV NODE_ENV=production
COPY --from=construction /app/.next/standalone ./
COPY --from=construction /app/.next/static ./.next/static
USER 10001:10001
EXPOSE 3000
CMD ["node", "server.js"]
