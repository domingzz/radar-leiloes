# Olho no Lote (antes Pátio, Radar de Leilões e Dou-lhe)

Nome da marca: `marca` em `config.yaml`. Páginas: `painel_template.html` e `marca_template.html` (as de `docs/` são geradas).
Nomes padronizados dos carros: `nomes.py`.

Robô que lê **Sodré Santoro, Freitas, Copart, VIP Leilões, Sold e Palácio dos Leilões** de hora em hora (07h17 às 22h17) e publica um painel com os carros dentro da sua faixa de valor.

Painel: https://domingzz.github.io/radar-leiloes/

## O que aparece em cada lote
Fotos em boa resolução (galeria + tela cheia), marca/modelo/versão, ano fab/mod, km, cor, combustível, condição (sem sinistro, pequena/média monta), dano, lance atual ou inicial, valor de referência (Copart), **status** (lances abertos, ao vivo, aguardando data, encerrado), **data e hora do leilão** com contagem regressiva, **local do pátio**, comitente, taxas e histórico dos lances vistos.

## Recursos do painel
- **Calculadora (🧮):** lance + comissão + pátio + documentação + frete + reforma estimada (condição × tipo de dano), revenda em % da FIPE, margem e lance máximo pra empatar. Tudo editável no card.
- **Lance provável e margem provável:** usa a mediana de vendidos parecidos quando existe histórico; senão, um % típico da FIPE pela condição (`lance_provavel_pct_fipe`).
- **FIPE:** consultada automaticamente (300 por rodada, com cache), priorizando pequena/média monta e modelos preferidos.
- **⭐ Meus favoritos:** marque carros no card (fica salvo no seu navegador).
- **Dias de leilão:** lotes agrupados por site e data.
- **Mercado:** histórico de valores finais por modelo/ano, que alimenta as comparações.
- **Alertas no Telegram (🔔 Seguir, 🎯 Alvo, 📅 Seguir dia):** veja abaixo como ligar.

## Ligar os alertas do Telegram (uma vez)
1. No Telegram, abra o **@BotFather** → `/newbot` → escolha um nome e um usuário (ex.: `radar_leiloes_will_bot`). Ele te dá um **token**.
2. No GitHub: **Settings → Secrets and variables → Actions → New repository secret**. Nome `TELEGRAM_TOKEN`, valor = o token. Save.
3. Abra seu bot no Telegram e mande `/start`.
4. Na próxima rodada (ou rode na hora em Actions), os botões 🔔 🎯 📅 aparecem no painel.

O que você segue fica salvo criptografado no repositório (`data/alertas.enc`), já que o repositório é público.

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
