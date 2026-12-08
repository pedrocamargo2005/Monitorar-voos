# Monitor de passagens para o Rio (26 a 30/05/2027)

Este programa roda sozinho nos servidores do GitHub, de graça, a cada 3 horas.
Não depende do seu computador ligado. A cada rodada ele:

1. pesquisa no Google Voos as idas de 26/05 para o Rio (GIG/SDU) saindo de
   Rio Preto e Ribeirão (a partir das 20h) e de São Paulo, Campinas, Uberlândia e Uberaba (a partir das 22h30);
2. pesquisa as voltas de 30/05, dando preferência às da tarde (saída entre 12h e 18h);
3. soma ida + volta e, se der **até R$ 1.400**, te manda mensagem no **Telegram** (e/ou e-mail);
4. uma vez por dia (por volta das 21h) manda um resumo com o melhor preço do momento,
   para você saber que o monitor continua funcionando.

Ele não repete o aviso da mesma passagem, a não ser que o preço caia mais.
Ele nunca compra nada: só pesquisa e avisa.

---

## Como colocar para funcionar (uns 15 minutos, só uma vez)

### 1) Criar o bot do Telegram (é por onde você vai receber os avisos)
1. No Telegram, procure **@BotFather**, mande `/newbot` e siga as instruções (escolha um nome qualquer).
2. Ele te dá um **token** parecido com `123456789:AAH...`. Guarde-o.
3. Abra o seu bot novo (o link que o BotFather mostra) e aperte **Iniciar** (ou mande "oi").
4. No navegador, abra `https://api.telegram.org/botSEU_TOKEN/getUpdates` (troque SEU_TOKEN).
   Procure `"chat":{"id":` e anote o número que vem logo depois. Esse é o **chat id**.

### 2) Criar o repositório no GitHub
1. Crie uma conta em https://github.com (se ainda não tiver).
2. Clique em **New repository**, dê um nome (ex.: `monitor-voos-rio`), marque **Private** e crie.
3. Na página do repositório, clique em **uploading an existing file** e arraste **todo o conteúdo** desta pasta,
   inclusive a pasta `.github` (no Mac ela fica oculta: aperte Cmd+Shift+. no Finder para vê-la;
   no Windows, ative "Itens ocultos" no Explorador).
   - Se a pasta `.github` não subir: clique em **Add file → Create new file**, escreva o nome
     `.github/workflows/monitor.yml` e cole dentro o conteúdo do arquivo `monitor.yml` desta pasta.
4. Clique em **Commit changes**.

### 3) Guardar as senhas (segredos) no GitHub
No repositório: **Settings → Secrets and variables → Actions → New repository secret**. Crie:

| Nome | Valor |
|---|---|
| `TELEGRAM_TOKEN` | o token do BotFather |
| `TELEGRAM_CHAT_ID` | o número do chat id |

Opcional, para receber também por e-mail (Gmail):

| Nome | Valor |
|---|---|
| `EMAIL_USER` | seu Gmail |
| `EMAIL_APP_PASSWORD` | uma "senha de app" do Google (myaccount.google.com → Segurança → Senhas de app) |
| `EMAIL_TO` | e-mail que vai receber (se vazio, usa o mesmo do EMAIL_USER) |

### 4) Ligar e testar
1. Aba **Actions** → se pedir, clique em **I understand my workflows, go ahead and enable them**.
2. Clique em **Monitor de passagens Rio** → **Run workflow** → **Run workflow**.
3. Em uns 3 a 5 minutos a rodada termina. Clique nela e abra o passo **Pesquisar voos** para ver o que ele achou.
   A partir daí ele roda sozinho a cada 3 horas.

Para testar se o Telegram está chegando, mude temporariamente `preco_maximo_total` para `2000`
no `config.json` (lápis de editar, no próprio GitHub), rode de novo e depois volte para `1400`.

---

## Como mudar as regras
Tudo fica no `config.json` (dá para editar no próprio site do GitHub):

- `preco_maximo_total`: preço máximo da ida + volta (por pessoa);
- `ida_a_partir_de`: horário mínimo de saída para cada cidade;
- `volta_tarde_inicio` / `volta_tarde_fim`: o que conta como "tarde";
- `avisar_tambem_volta_fora_da_tarde`: se `true`, também avisa quando a volta barata não é à tarde (com um alerta ⚠️);
- `aceitar_volta_para_outra_cidade`: se `true`, aceita ir por uma cidade e voltar para outra (vem marcado no aviso);
- `max_paradas`: número máximo de conexões (padrão 1).

Para mudar a frequência, edite a linha `cron` em `.github/workflows/monitor.yml`.

## Para desligar
Aba **Actions** → **Monitor de passagens Rio** → botão **⋯** → **Disable workflow**.
Ele também para sozinho quando chegar o dia 26/05/2027.

## Se algo der errado
- Se o Google mudar a página ou bloquear a pesquisa, o resumo diário avisa que não conseguiu ler os voos.
  Os prints da página ficam guardados na rodada (aba Actions → a rodada → **Artifacts → debug**).
- Os preços são do Google Voos, por 1 adulto, em reais. Sempre confira no site da companhia antes de comprar.
