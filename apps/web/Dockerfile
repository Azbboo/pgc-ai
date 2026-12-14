FROM node:24-alpine

WORKDIR /app
RUN corepack enable

ARG NPM_REGISTRY=https://registry.npmmirror.com
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml /app/
COPY apps/web/package.json /app/apps/web/package.json
COPY packages/api-contract/package.json /app/packages/api-contract/package.json
RUN --mount=type=cache,id=pgc-pnpm-store,target=/root/.local/share/pnpm/store \
    npm_config_registry="${NPM_REGISTRY}" \
    npm_config_fetch_timeout=180000 \
    npm_config_fetch_retries=5 \
    pnpm install --frozen-lockfile --filter @pgc-ai/web --store-dir=/root/.local/share/pnpm/store

COPY packages/api-contract /app/packages/api-contract
COPY apps/web /app/apps/web
WORKDIR /app/apps/web

ARG NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
ARG NEXT_PUBLIC_WS_BASE_URL=ws://localhost:8000/ws/v1
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL} \
    NEXT_PUBLIC_WS_BASE_URL=${NEXT_PUBLIC_WS_BASE_URL} \
    NEXT_TELEMETRY_DISABLED=1

RUN pnpm build

EXPOSE 3000
CMD ["pnpm", "start"]
