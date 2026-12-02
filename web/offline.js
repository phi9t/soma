const button = document.getElementById("offline");
const notice = document.getElementById("notice");

function showCached() {
  button.textContent = "Offline cached";
  button.title = "Check for an updated offline copy";
}

async function offlineStatus() {
  const registration = await navigator.serviceWorker.getRegistration("./");
  if (!registration?.active) return;
  const channel = new MessageChannel();
  channel.port1.onmessage = ({data}) => {
    if (data.cached) showCached();
    channel.port1.close();
  };
  registration.active.postMessage({type: "offline-status"}, [channel.port2]);
}

button.onclick = async () => {
  button.disabled = true;
  notice.textContent = "Checking offline assets…";
  try {
    if (!navigator.serviceWorker) throw Error("Service workers unavailable");
    // A denied persistence request still permits ordinary Cache Storage.
    await navigator.storage?.persist?.().catch(() => false);
    await navigator.serviceWorker.register("./sw.js");
    const registration = await navigator.serviceWorker.ready;
    const channel = new MessageChannel();
    channel.port1.onmessage = ({data}) => {
      notice.textContent = data.text;
      if (data.done) {
        if (data.ok) showCached();
        button.disabled = false;
        channel.port1.close();
      }
    };
    registration.active.postMessage({type: "cache-all"}, [channel.port2]);
  } catch (error) {
    notice.textContent = error.message;
    button.disabled = false;
  }
};

if (navigator.serviceWorker) offlineStatus().catch(() => {});
