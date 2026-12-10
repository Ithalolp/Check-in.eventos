(function () {
  const { url, counterUrl, csrf } = window.CHECKIN;
  const video = document.getElementById("video");
  const box = document.getElementById("resultado");
  const resultLabel = document.getElementById("result-label");
  const resultName = document.getElementById("result-name");
  const resultTime = document.getElementById("result-time");
  const counter = document.getElementById("checkin-counter");
  const btnIniciar = document.getElementById("iniciar");
  const btnParar = document.getElementById("parar");
  let leitor = null;
  let bloqueado = false;
  let audioContext = null;

  function prepararAudio() {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return;
    try {
      if (!audioContext) audioContext = new AudioContextClass();
      if (audioContext.state === "suspended") {
        audioContext.resume().catch((error) => console.error("Não foi possível ativar o áudio do check-in.", error));
      }
    } catch (error) {
      console.error("Não foi possível preparar o áudio do check-in.", error);
    }
  }

  function bip(ok) {
    if (!audioContext) return;
    const oscillator = audioContext.createOscillator();
    const gain = audioContext.createGain();
    oscillator.frequency.value = ok ? 880 : 220;
    gain.gain.value = 0.08;
    oscillator.connect(gain);
    gain.connect(audioContext.destination);
    oscillator.start();
    oscillator.stop(audioContext.currentTime + 0.12);
  }

  function mostrar(ok, nome, hora) {
    box.className = "resultado " + (ok ? "ok" : "erro");
    box.hidden = false;
    resultLabel.textContent = ok ? "ENTRADA LIBERADA" : "ENTRADA RECUSADA";
    resultName.textContent = nome;
    resultTime.textContent = hora || "";
    if (typeof navigator.vibrate === "function") navigator.vibrate(ok ? 80 : [180, 60, 180]);
    bip(ok);
  }

  async function atualizarContagem() {
    try {
      const response = await fetch(counterUrl, { headers: { "Accept": "application/json" }, cache: "no-store" });
      if (!response.ok) throw new Error("Falha ao carregar a contagem.");
      const data = await response.json();
      counter.textContent = `Entraram ${data.presentes} de ${data.inscritos}`;
    } catch (error) {
      counter.textContent = "Contagem indisponível";
    }
  }

  async function validar(token) {
    if (bloqueado) return;
    bloqueado = true;
    try {
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ token }),
      });
      const d = await r.json();
      if (d.ok) mostrar(true, d.nome, d.hora);
      else mostrar(false, d.mensagem || "Falha na validação.", "");
    } catch (error) {
      mostrar(false, "Sem conexão com o servidor. Tente novamente.", "");
    } finally {
      setTimeout(() => { bloqueado = false; }, 2500);  // evita ler o mesmo QR várias vezes
    }
  }

  btnIniciar.addEventListener("click", async () => {
    prepararAudio();
    if (!window.ZXing) { mostrar(false, "Biblioteca do leitor não carregou. Use o campo de código."); return; }
    try {
      leitor = new ZXing.BrowserQRCodeReader();
      btnIniciar.hidden = true; btnParar.hidden = false;
      await leitor.decodeFromVideoDevice(null, video, (resultado) => {
        if (resultado) validar(resultado.getText());
      });
    } catch (e) {
      btnIniciar.hidden = false; btnParar.hidden = true;
      mostrar(false, "Não foi possível acessar a câmera. Verifique a permissão e se o acesso é HTTPS.");
    }
  });

  btnParar.addEventListener("click", () => {
    if (leitor) leitor.reset();
    btnIniciar.hidden = false; btnParar.hidden = true;
  });

  document.getElementById("form-token").addEventListener("submit", (ev) => {
    ev.preventDefault();
    prepararAudio();
    const campo = document.getElementById("token");
    if (campo.value.trim()) { validar(campo.value.trim()); campo.value = ""; }
  });

  atualizarContagem();
  window.setInterval(atualizarContagem, 5000);
})();
