# Radar de Leilões

Robô que varre Sodré Santoro, Freitas, Copart e Guariglia 3x por dia, filtra os carros pelos critérios do `config.yaml` e publica um painel.

## Colocar no ar (uma vez só, ~10 min)

1. Crie um repositório no GitHub (pode ser **público**, assim o Actions é ilimitado e o Pages é grátis), ex.: `radar-leiloes`.
2. Suba todos os arquivos desta pasta, **incluindo a pasta `.github`** (no site: *Add file > Upload files*, arraste a pasta inteira).
3. **Settings > Actions > General > Workflow permissions** → marque *Read and write permissions* → Save.
4. Aba **Actions** → *Robo de leiloes* → **Run workflow** (primeira rodada manual, leva uns 5–10 min).
5. **Settings > Pages** → Source: *Deploy from a branch* → Branch `main`, pasta `/docs` → Save.
   O painel fica em `https://SEU-USUARIO.github.io/radar-leiloes/`.

Depois disso ele roda sozinho às 07h17, 13h17 e 19h17.

## Ajustar critérios
Edite `config.yaml` direto no GitHub (ícone de lápis). Vale na próxima rodada.

## Base para Excel
`docs/lotes.csv` (separador `;`) → abra no Excel ou puxe por Power Query: *Data > Get Data > From Web* com a URL `https://SEU-USUARIO.github.io/radar-leiloes/lotes.csv`.

## Se um site vier zerado
Veja o log da rodada em **Actions**: cada site imprime `[site] N cards + N itens JSON`. Zero normalmente significa que o endereço da listagem mudou: abra a busca de carros do site, copie a URL e troque em `config.yaml > sites`.

## Limitações
- A leitura é genérica (texto dos cards). Ano, lance e condição são deduzidos do texto; quando o card não diz a condição, o lote aparece como **"Conferir condição"**.
- FIPE é a **média das versões** do modelo naquele ano (o card raramente traz a versão exata) — serve pra ranquear, não pra decidir.
- Lance mostrado não inclui comissão do leiloeiro (~5%), taxas de pátio e documentação.
- Confira os termos de uso de cada site; o robô acessa só páginas públicas, poucas vezes por dia.
