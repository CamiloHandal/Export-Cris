# Export-CRIS

Programa para exportar automaticamente todas as fichas da sua conta do **C.R.I.S. (Ordem Paranormal)** antes do encerramento da plataforma.

## O que ele salva
Para cada personagem da sua conta, cria uma pasta com:
- **`<Personagem>_ficha.pdf`**: PDF completo com cabeçalho, foto, atributos, status, perícias e **todas as 5 abas** (Combate, Habilidades, Rituais, Inventário e Descrição).
- **`<Personagem>_ficha.html`**: versão web offline da ficha para abrir em qualquer navegador.
- **`<Personagem>_dados.json`**: backup completo em JSON com todos os dados estruturados + estado interno capturado.
- **`retrato.png/jpg`**: imagem original do personagem baixada localmente.

Além disso, gera um **`index.html`** na pasta de backup com um catálogo visual de todas as suas fichas.

---

## Como usar (para quem recebeu o `Export-Cris.exe`)
1. Baixe o arquivo **`Export-Cris.exe`** e dê dois cliques nele.
   - *Se o Windows mostrar uma tela azul ("O Windows protegeu o computador"), clique em **Mais informações** → **Executar assim mesmo** (isso acontece apenas porque o programa não tem assinatura digital paga).*
2. Escolha a pasta onde deseja salvar (por padrão: `Documentos\Backup_CRIS`).
3. Clique em **Iniciar Exportação**.
4. Uma janela do Chrome ou Edge vai abrir no site do C.R.I.S. — **faça login na sua conta normalmente**.
5. Assim que a lista de agentes aparecer, o programa passa por cada ficha sozinho e avisa quando terminar!

> **Requisitos:** Apenas Windows 10/11 com Google Chrome ou Microsoft Edge instalado (não precisa instalar Python nem nada extra).

---

## Como compilar o `.exe` (para desenvolvedores)
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python build_exe.py
```
O executável será gerado em `dist\Export-Cris.exe`.
