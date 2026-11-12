# Monitor de preços de notebooks

Procura notebooks no **Mercado Livre** e na **OLX** e manda uma notificação no celular quando aparece um anúncio dentro da faixa de preço que você definiu.

## 1. Configurar o celular (ntfy, grátis e sem cadastro)
1. Instale o app **ntfy** (Android/iPhone).
2. Toque em **+** e assine um tópico com um nome difícil de adivinhar, ex.: `notebook-joao-x7k92`.
3. Coloque esse mesmo nome em `ntfy_topic` no `config.json`.

## 2. Ajustar as buscas
Edite `config.json`: termo, `preco_maximo`, `preco_minimo` (evita anúncio falso ou de peça) e `palavras_excluidas`.

## 3. Rodar
```
python -m pip install -r requirements.txt
python monitor.py --uma-vez   # uma verificação só (teste)
python monitor.py             # fica verificando a cada N minutos
```
Cada anúncio só gera alerta uma vez (fica salvo em `vistos.json`).
Na primeira execução ele só registra os anúncios que já existem, sem alertar; daí em diante avisa só os novos. Para receber tudo logo de cara, use `--alertar-tudo`.

## Onde ele procura
| Fonte | O que cobre |
|---|---|
| OLX | usados, anúncios novos |
| Zoom | comparador: Magalu, Americanas, Amazon, KaBuM, Fast Shop, Mercado Livre e outras (quando listados) |
| KaBuM | loja direta |
| Pelando | promoções da comunidade: Mercado Livre, Amazon, Shopee, Americanas... (ignora as expiradas) |
| Dell | loja oficial |
| Asus | loja oficial |

Não entram (bloqueiam acesso automático ou só carregam com JavaScript): Mercado Livre direto, Magalu, Casas Bahia/Ponto/Extra, Pichau, Shopee, Terabyte, Americanas direto.

## Alertas
- **Celular**: notificação do ntfy com bolinha verde.
- **Área de trabalho**: notificação do Windows no canto da tela com ícone verde e botão "Abrir anúncio".
- **Terminal** (rodando à mão): a linha do achado aparece em verde.

Nas lojas, o mesmo produto fica anunciado e o preço muda: o script guarda o preço já avisado e **avisa de novo se baixar mais de 2%**.

## Mercado Livre
O Mercado Livre bloqueia acesso automático direto (tela de verificação, e a API pública responde 403). Caminhos que funcionam:
- **Pelo Zoom** (já incluso): ofertas do ML aparecem quando o Zoom as lista.
- **App do Mercado Livre**: favorite o anúncio; o app avisa quando o preço baixa.
- **Pelando** (app grátis): crie um alerta de palavra-chave, ex. "notebook ryzen". A comunidade posta promoções do ML, Amazon, etc., e o app notifica.

## Nuvem (GitHub Actions) + PC
- **Nuvem**, a cada 30 min, 24h, mesmo com o PC desligado: Zoom, KaBuM, Asus.
  Repositório privado `monitor-notebooks` → aba Actions mostra cada execução (botão "Run workflow" roda na hora).
- **PC**, quando ligado: OLX, Pelando, Dell (bloqueiam servidores na nuvem).
- Rodar tudo no PC à mão: `python monitor.py --uma-vez --todas-fontes`.
- Depois de mudar o `config.json` ou o `monitor.py`, envie para a nuvem com `git pull` e depois `git push`.

## Agendamento
Já existe a tarefa **"Monitor Notebooks"** no Agendador de Tarefas do Windows, rodando a cada 30 min sem janela. O histórico de cada execução fica em `monitor.log`.
- Parar: Agendador de Tarefas → "Monitor Notebooks" → Desabilitar (ou Excluir).
- Celular: assine no app ntfy o tópico que está em `ntfy_topic` no `config.json`.

## Observações
- Os sites mudam o HTML de vez em quando; se uma fonte começar a mostrar "0 anúncios lidos", o seletor precisa de ajuste.
- A OLX às vezes bloqueia acessos automáticos (erro 403).
- Para rodar com o PC ligado sem janela aberta, use o Agendador de Tarefas do Windows com `python monitor.py --uma-vez` a cada 30 min.
