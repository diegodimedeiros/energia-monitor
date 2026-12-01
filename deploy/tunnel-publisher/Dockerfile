FROM node:24-slim
# versão fixa: mesma usada nos deploys manuais do Pages até aqui
RUN npm install -g wrangler@4.86.0 && npm cache clean --force
# script fora do HOME: /home/node é tmpfs no compose (cache do wrangler) e o
# resto do sistema de arquivos é somente leitura.
WORKDIR /app
COPY publicar.mjs .
USER node
CMD ["node", "publicar.mjs"]
