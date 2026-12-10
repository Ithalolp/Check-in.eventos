# Check-in de Eventos — Equipe 08

Plataforma web para eventos acadêmicos: inscrição livre, ingresso único com QR Code e controle de entrada.
Tecnologias: **Python + Flask** (servidor), **PostgreSQL no Supabase** (banco), HTML/CSS/JavaScript (telas),
`qrcode` (gera o QR), ZXing (lê o QR pela câmera), Chart.js (gráficos).

Quando o PostgreSQL fica indisponível, a aplicação registra o erro no servidor e responde com uma página de indisponibilidade HTTP 503, sem expor detalhes técnicos ao visitante nem alterar os dados.

---


