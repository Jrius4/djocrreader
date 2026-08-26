FROM node:20-slim

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

EXPOSE 3034

CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3034"]
