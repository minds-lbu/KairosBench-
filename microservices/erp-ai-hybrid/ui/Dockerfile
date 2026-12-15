# Two stages: build the console with Node, ship only the static result on nginx.
#
# The previous console shipped no build step, to keep a drifting lockfile out of a
# reproducible artefact. That concern is answered rather than dropped: every version in
# package.json is exact, package-lock.json is committed, and the image builds with
# `npm ci`, which fails rather than resolves if the lockfile and manifest disagree. The
# runtime image still carries no JavaScript toolchain — just nginx and static files.
FROM node:22-alpine AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts index.html ./
COPY src/ ./src/
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
