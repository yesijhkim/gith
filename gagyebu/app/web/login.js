const $ = (i) => document.getElementById(i);
$("f").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("go").disabled = true; $("e").textContent = "";
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json", "X-App": "1" },
      body: JSON.stringify({ password: $("pw").value, code: $("code").value }) });
    const j = await r.json();
    if (j.ok) { location.href = "/"; return; }
    $("e").textContent = j.error || "로그인하지 못했습니다";
    $("code").value = ""; $("code").focus();
  } catch (e) { $("e").textContent = "가계부 프로그램에 연결할 수 없습니다. PC에서 가계부가 켜져 있는지 확인하세요."; }
  $("go").disabled = false;
});
$("pw").focus();
