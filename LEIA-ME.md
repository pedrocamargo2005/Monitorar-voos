# Monitor de passagens para o Rio (26 a 30/05/2027)

Um robô que roda sozinho nos servidores do GitHub (de graça, sem precisar do seu computador),
procura passagens para o Rio de Janeiro e te avisa **pelo Discord** quando achar ida + volta
até **R$ 1.400** por pessoa. Ele também mantém um **site para o celular** com os preços.

Ele **nunca compra nada**: só pesquisa e avisa.

---

## As regras da viagem (ficam no `config.json`)

| Regra | Valor atual |
|---|---|
| Ida | 26/05/2027, à noite |
| Volta | 30/05/2027, de preferência à tarde (12h às 18h); outros horários aparecem marcados com ⚠️ |
| Saindo de Rio Preto ou Ribeirão | ida a partir das 20h |
| Saindo de São Paulo, Campinas, Uberlândia ou Uberaba | ida a partir das 22h30 |
| Conexões | no máximo 1 |
| Ida que chega de madrugada | aceita até 02h (depois disso é ignorada) |
| Cidade sem voo na noite do dia 26 | o robô pesquisa a ida no dia 27, nos primeiros voos (até 09h; se não houver, o mais barato do dia), com volta no dia 30 de preferência à tarde. Aparece com ⚠️ |
| Limite | R$ 1.400 ida + volta, por pessoa |
| Ir por uma cidade e voltar por outra | o robô sempre mostra primeiro a volta para a mesma cidade de onde você saiu; voltar por outra cidade só aparece quando não há essa opção, e vem com ⚠️ |

Para mudar qualquer regra: abra o `config.json` no GitHub, clique no lápis ✏️, altere e clique em
**Commit changes**. O robô roda na hora com as regras novas.

Observação: no Google, as cidades são pesquisadas em 3 grupos (campo `"grupo_google"`):
Rio Preto + Ribeirão, São Paulo + Campinas (GRU, CGH e VCP) e Uberlândia + Uberaba.
Cada grupo é uma página só, o que reduz o número de acessos ao Google.

### Melhores dias (datas flexíveis)
Além de 26/05 e 30/05, o robô compara **idas de 26 a 28/05, com volta sempre no dia 30/05** (a Maratona do
Rio 2027 vai de 27 a 30/05). A ida nunca sai antes do horário da sua cidade na noite do dia 26 (20h ou 22h30); nos dias 27 e 28 vale qualquer horário. Para não ser bloqueado, ele faz
isso em rodízio:
- **Google:** a cada rodada lê 2 páginas de outras datas (as que estão há mais tempo sem leitura);
  cada leitura vale por 36 horas. Em poucas horas o quadro fica completo.
- **MaxMilhas:** confere, em cada rodada, até 6 dos pares de dias mais baratos que o Google achou.
- Se o Google acusar "tráfego incomum", o robô para de pesquisar nele por 90 minutos.

No site aparece o quadro **Melhores dias** (preço para cada dia de ida, com volta no dia 30), e no Discord
chega aviso com ⚠️ quando outras datas ficarem até o limite. As datas ficam em
`"datas_flexiveis"` no `config.json`.

A Momondo foi testada (09/12/2026), mas pede CAPTCHA, como o Kayak; por isso não entrou.

Assim nenhuma cidade fica sem preço no site. Para mudar o dia ou o horário limite dessa
alternativa, edite `"ida_alternativa": {"data": "2027-05-27", "ate": "09:00"}` no `config.json`.

## De onde vêm os preços (pasta `fontes/`)

| Fonte | Arquivo | Como pesquisa | Situação |
|---|---|---|---|
| Google Voos | `fontes/google_voos.py` | trechos de ida e de volta, depois combina | ✅ funciona, mas o Google recusa cerca de metade das páginas ("Algo deu errado"). O robô tenta de novo e, se não der, usa a última leitura boa daquela página (até 3 h) |
| MaxMilhas | `fontes/maxmilhas.py` | ida e volta juntas | ✅ funciona (preço no PIX; o valor sem PIX vem junto). Em Ribeirão e Uberaba às vezes não devolve ofertas |

Para voos nacionais, o preço de ida e volta no Google é a soma dos dois trechos (conferido:
R$ 890 + R$ 890 = R$ 1.780 nas duas formas de busca). Por isso lá ele lê os trechos e combina.

Kayak, Skyscanner, Decolar e 123milhas foram testadas, mas bloqueiam acessos automáticos
(pedem CAPTCHA ou recusam o acesso), então foram retiradas. O robô não tenta driblar esses
bloqueios. Os sites das companhias (Azul, LATAM, GOL) não são pesquisados.

## Quando ele pesquisa

| Robô | Quando (horário de Brasília) |
|---|---|
| **Google Voos** (arquivo `.github/workflows/monitor.yml`) | de 30 em 30 minutos das 06h às 21h30; de hora em hora das 22h às 05h |
| **MaxMilhas** (arquivo `.github/workflows/fontes-extras.yml`) | 07h10, 12h10, 18h10 e 22h10, e também logo depois que o Google achar preço até o limite |

- A MaxMilhas pesquisa só as cidades onde o Google encontrou ida no horário pedido
  (para a rodada não passar de ~15 minutos). Para pesquisar todas, troque
  `"fontes_extras_origens": "auto"` por `"todas"` no `config.json`.
- Os dois robôs nunca rodam ao mesmo tempo: se um começar enquanto o outro está rodando, ele espera na fila.
- Há pausas entre as pesquisas para reduzir o risco de bloqueio.
- O horário do GitHub pode atrasar alguns minutos em momentos de muito movimento; isso é normal.
- Na aba Actions às vezes aparece uma rodada **cancelada** (cinza). Isso acontece quando duas
  rodadas ficam esperando na fila ao mesmo tempo: o GitHub mantém só a mais nova. Não é erro.
- O robô para sozinho em 26/05/2027.

## Avisos no Discord

Você recebe mensagem quando:
1. **Achar ida + volta até o limite**: site, voos, total, link e o preço no outro site.
   Quando quem achou foi o Google, a MaxMilhas roda logo em seguida e chega uma segunda
   mensagem com a comparação. A mesma passagem não é avisada de novo, a não ser que o preço caia.
   Se a passagem barata for a alternativa (ida no dia 27), o aviso vem com ⚠️ dizendo isso.
2. **Resumo diário** por volta das 21h, com o melhor preço do momento e o melhor de cada cidade.
3. **Uma fonte ficar mais de 24h sem funcionar** (um aviso só por vez; se ela voltar e cair de novo, avisa de novo).


---

## O que você precisa fazer (uma vez só)

### 1) Criar o webhook do Discord (é por ele que chegam os avisos)
1. No Discord, entre no seu servidor (se não tiver um, clique no **+** na barra da esquerda → **Criar o meu** → **Para mim e meus amigos**).
2. Passe o mouse no canal onde quer receber os avisos e clique na engrenagem ⚙️ (**Editar canal**).
3. **Integrações** → **Webhooks** → **Novo webhook**.
4. Dê um nome (ex.: "Monitor de passagens") e clique em **Copiar URL do webhook**.
   Essa URL é como uma senha: não publique em lugar nenhum.

### 2) Guardar o webhook no GitHub (Secret)
1. No repositório, clique em **Settings** (Configurações) → **Secrets and variables** → **Actions**.
2. Clique em **New repository secret**.
3. Em **Name** escreva exatamente `DISCORD_WEBHOOK_URL`. Em **Secret**, cole a URL copiada. Clique em **Add secret**.
4. Na mesma tela, apague os Secrets antigos do Telegram e do e-mail, se existirem
   (`TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, `EMAIL_USER`, `EMAIL_APP_PASSWORD`, `EMAIL_TO`): clique no lixinho 🗑️ ao lado de cada um.

### 3) (Opcional) Ser marcado (@) nos avisos
1. No Discord: **Configurações de usuário** (engrenagem perto do seu nome) → **Avançado** → ligue o **Modo de desenvolvedor**.
2. Clique com o botão direito no seu nome (no celular: toque e segure) → **Copiar ID do usuário**. É um número comprido.
3. Coloque esse número em **um** destes lugares:
   - no `config.json`, no campo `"discord_user_id": ""` (fica entre as aspas); ou
   - num Secret chamado `DISCORD_USER_ID` (mesmo caminho do passo 2).
   Como o repositório é público, o `config.json` pode ser visto por qualquer pessoa. O ID do
   Discord não é senha, mas se preferir que ele não apareça, use o Secret.

### 4) Ligar o site para o celular (GitHub Pages)
1. **Settings** → **Pages** (no menu da esquerda).
2. Em **Build and deployment** → **Source**, escolha **Deploy from a branch**.
3. Em **Branch**, escolha **main** e a pasta **/ (root)**. Clique em **Save**.
4. Em 1 a 3 minutos o site fica no ar em:
   **https://pedrocamargo2005.github.io/Monitorar-voos/**
   Dica: abra no celular e use "Adicionar à tela de início" para virar um ícone.

O site só mostra o que o robô salvou (`estado.json` e `historico.json`); ele não pesquisa preços
e não mostra nenhum token, webhook ou ID.

---

## Como acompanhar e testar
- Aba **Actions**: lista cada rodada. ✅ verde = funcionou; ❌ vermelho = falhou.
- Para rodar na hora: **Actions** → escolha o robô na esquerda → **Run workflow** → **Run workflow**.
- O que aconteceu na última rodada fica em `logs/ultima_google.log` e `logs/ultima_extras.log`.
- Prints das falhas: abra a rodada em **Actions** → seção **Artifacts** no fim da página.

## Arquivos
| Arquivo | Para que serve |
|---|---|
| `config.json` | todas as regras e ajustes |
| `monitor.py` | o "maestro": roda as fontes, aplica as regras, guarda os dados e manda os avisos |
| `regras.py` | decide se uma oferta serve (horários, conexões, limite) |
| `discord.py` | envio dos avisos |
| `fontes/` | um arquivo por site de preços |
| `index.html` | o site para o celular |
| `estado.json` | situação atual: melhor preço, status de cada fonte, avisos já enviados |
| `historico.json` | todas as leituras até a viagem (para o gráfico) |
| `cache_google.json` | última leitura boa de cada página do Google (usada quando o Google recusa) |
| `.github/workflows/` | os horários dos robôs |

## Limpeza (opcional)
Durante os testes foi criado um ramo chamado `recon`. Ele não faz nada, mas se quiser apagar:
na página do repositório clique em **branches** (perto do nome `main`) → lixeira 🗑️ ao lado de `recon`.

## Para desligar
**Actions** → escolha o robô → botão **⋯** → **Disable workflow** (faça nos dois robôs).
