# Export-CRIS

Programa simples para exportar automaticamente todas as fichas da sua conta do **C.R.I.S. (Ordem Paranormal)** e importá-las diretamente para o **[Ordo Realitas](https://ordorealitas.com/)**.

## Download (Windows)
👉 **[Baixar Export-Cris.exe (última versão)](https://github.com/CamiloHandal/Export-Cris/releases/latest/download/Export-Cris.exe)**

> **Requisitos:** Windows 10 ou 11 (64-bit) com Google Chrome ou Microsoft Edge instalado. Não precisa instalar Python nem nenhuma dependência.

## Como usar

### Aba 1 — Minha Conta (Exportar do C.R.I.S.)
1. Baixe e dê dois cliques em **`Export-Cris.exe`**.
   - *Se o Windows mostrar uma tela azul ("O Windows protegeu o computador"), clique em **Mais informações** → **Executar assim mesmo** (acontece apenas porque o programa não tem assinatura digital paga).*
2. Escolha a pasta onde deseja salvar o backup (por padrão: `Documentos\Backup_CRIS`).
3. Clique em **Iniciar Exportação**.
4. Faça login na sua conta do C.R.I.S. na janela do Chrome/Edge que abrir e aguarde!

### Aba 2 — Por Links Públicos (ideal para amigos no celular)
1. Digite o **Nome do jogador** (será criada uma pasta com esse nome, e dentro dela uma subpasta para cada personagem).
2. Cole 1 ou vários links de fichas públicas do C.R.I.S. (um por linha ou colados direto do WhatsApp).
3. Clique em **Exportar Links** — não precisa nem fazer login!

### Aba 3 — Importar para o FichasOP (`fichasop.com`)
1. Abra a aba **3. FichasOP** e confirme a pasta do backup do C.R.I.S. (ou a pasta de um jogador).
2. Clique em **Importar no FichasOP** e faça login na sua conta na janela do navegador que abrir.
3. O programa cria e preenche automaticamente cada ficha no FichasOP (foto, origem, classe, atributos, PV/PD/SAN/PE, proficiências, perícias, ataques, inventário, habilidades, rituais e história/anotações)!

### Aba 4 — Importar para o Ordo Realitas
1. Abra a aba **4. Ordo Realitas**.
2. Confirme a pasta do backup (ou a pasta de um jogador específico).
3. Clique em **Importar no Ordo Realitas** e faça login com Google no site que abrir.
4. O programa converte cada ficha (atributos, PV/PD/PE/SAN, perícias, ataques, habilidades, rituais, inventário, descrição e retrato) e cria automaticamente na sua conta!
   - *(Opcional: o botão **Só converter JSONs** gera os arquivos `*_ordorealitas.json` sem abrir o navegador, caso queira importar manualmente ficha por ficha.)*

### Aba 4 — C.R.I.S. Offline (100% local, sem internet)
1. Abra a aba **4. C.R.I.S. Offline** e clique em **Abrir C.R.I.S. Offline no Navegador**.
2. Ele importa automaticamente todas as fichas e fotos do seu `Backup_CRIS` e abre uma interface offline com o mesmo layout do C.R.I.S. (3 colunas, pentagrama de atributos, barras de PV/PE/SAN/PD, perícias com rolagem de dados e as 5 abas editáveis), salvando tudo localmente no seu PC!

## O que é salvo no backup
Para cada personagem da sua conta, é criada uma pasta com:
- **`<Personagem>_ficha.pdf`**: PDF completo com foto, atributos, status, perícias em 2 colunas e **todas as 5 abas** (Combate, Habilidades, Rituais, Inventário e Descrição).
- **`<Personagem>_ficha.html`**: versão offline da ficha para abrir em qualquer navegador.
- **`<Personagem>_dados.json`**: backup completo em JSON com todos os dados estruturados.
- **`<Personagem>_ordorealitas.json`**: versão já convertida pronta para o Ordo Realitas.
- **`retrato.png/jpg`**: imagem original do personagem salva localmente.

Também é gerado um **`index.html`** na raiz da pasta de backup com um catálogo visual de todas as suas fichas.

---

## Como compilar o `.exe` (para desenvolvedores)
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python build_exe.py
```
O executável será gerado em `dist\Export-Cris.exe`.
