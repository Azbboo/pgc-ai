FROM node:24-alpine

WORKDIR /app
RUN corepack enable

COPY package.json pnpm-workspace.yaml pnpm-lock.yaml /app/
COPY apps/web/package.json /app/apps/web/package.json
COPY packages/api-contract/package.json /app/packages/api-contract/package.json
RUN pnpm install --frozen-lockfile --filter @pgc-ai/web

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
