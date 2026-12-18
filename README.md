# Radar de Leilões

Robô que lê **Sodré Santoro, Freitas e Copart** 3x por dia (07h17, 13h17, 19h17) e publica um painel com os carros dentro da sua faixa de valor.

Painel: https://domingzz.github.io/radar-leiloes/

## O que aparece em cada lote
Fotos em boa resolução (galeria + tela cheia), marca/modelo/versão, ano fab/mod, km, cor, combustível, condição (sem sinistro, pequena/média monta), dano, lance atual ou inicial, valor de referência (Copart), **status** (lances abertos, ao vivo, aguardando data, encerrado), **data e hora do leilão** com contagem regressiva, **local do pátio**, comitente, taxas e histórico dos lances vistos.

## Ajustar critérios
Edite `config.yaml` direto no GitHub (ícone de lápis). Vale na próxima rodada.
- `lance_max` / `lance_min`: faixa de valor.
- `referencia_max_sem_lance`: lotes ainda sem lance entram se o valor de referência do site for até esse valor.
- `ano_min`, `excluir` (enchente, grande monta etc.), `favoritos` (só ganham estrela, não filtram).
- `copart_incluir_sem_data`: liga os milhares de carros que acabaram de chegar no pátio da Copart (sem data nem classificação).

## Rodar na hora
Aba **Actions** → *Robo de leiloes* → **Run workflow**.

## Excel
`https://domingzz.github.io/radar-leiloes/lotes.csv` (separador `;`) → *Data > Get Data > From Web*.

## Limitações
- Guariglia não entra: o site bloqueia acesso automatizado.
- O lance mostrado não inclui comissão do leiloeiro (~5%), pátio e documentação. A Sodré informa as taxas em "Mais detalhes".
- Um lote some da listagem quando é vendido ou retirado. Aí ele aparece como encerrado por alguns dias e depois sai.
