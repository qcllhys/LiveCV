FROM node:22-alpine AS builder
WORKDIR /app
COPY package.json package-lock.json ./
ARG NPM_REGISTRY=https://registry.npmjs.org
RUN npm ci --registry="$NPM_REGISTRY"
COPY . .
ARG NEXT_PUBLIC_API_BASE_URL=/backend-api
ARG LIVECV_BACKEND_INTERNAL_URL=http://backend:8000
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
ENV LIVECV_BACKEND_INTERNAL_URL=$LIVECV_BACKEND_INTERNAL_URL
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
ENV LIVECV_BACKEND_INTERNAL_URL=http://backend:8000
COPY --chown=node:node --from=builder /app/package.json /app/package-lock.json ./
COPY --chown=node:node --from=builder /app/node_modules ./node_modules
COPY --chown=node:node --from=builder /app/.next ./.next
COPY --chown=node:node --from=builder /app/public ./public
USER node
EXPOSE 3000
CMD ["npm", "start"]
