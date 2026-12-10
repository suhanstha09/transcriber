chrome.action.onClicked.addListener(async (tab) => {
  if (tab.id === undefined) {
    return;
  }

  const dashboardUrl = chrome.runtime.getURL("dashboard.html");
  const session = await chrome.storage.session.get(["dashboardTabId"]);

  if (!tab.url?.startsWith(chrome.runtime.getURL(""))) {
    await chrome.storage.session.set({ targetTabId: tab.id });
  }

  let dashboard;
  if (typeof session.dashboardTabId === "number") {
    try {
      dashboard = await chrome.tabs.get(session.dashboardTabId);
    } catch (error) {
      if (!error.message.startsWith("No tab with id:")) throw error;
    }
  }

  if (dashboard) {
    await chrome.tabs.update(dashboard.id, { active: true });
  } else {
    const newDashboard = await chrome.tabs.create({ url: dashboardUrl });
    await chrome.storage.session.set({ dashboardTabId: newDashboard.id });
  }
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  const session = await chrome.storage.session.get(["dashboardTabId", "targetTabId"]);
  const keysToRemove = [];
  if (session.dashboardTabId === tabId) keysToRemove.push("dashboardTabId");
  if (session.targetTabId === tabId) keysToRemove.push("targetTabId");
  if (keysToRemove.length) await chrome.storage.session.remove(keysToRemove);
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.type !== "fill-irs-description") {
    return;
  }

  (async () => {
    const { targetTabId } = await chrome.storage.session.get(["targetTabId"]);
    if (typeof targetTabId !== "number") {
      throw new Error("Open the IRS form and click the extension button first.");
    }

    const [execution] = await chrome.scripting.executeScript({
      target: { tabId: targetTabId },
      func: fillDescriptionField,
      args: [
        message.text,
        message.callerNumber,
        message.selectedDescriptionIndex,
        message.selectedNumberIndex,
      ],
    });
    sendResponse(execution.result);
  })().catch((error) => {
    sendResponse({ error: error.message });
  });

  return true;
});

function fillDescriptionField(text, callerNumber, selectedDescriptionIndex, selectedNumberIndex) {
  const cleanCallerNumber = typeof callerNumber === "string" ? callerNumber.trim() : "";
  const hasCallerNumber = cleanCallerNumber && cleanCallerNumber.toLowerCase() !== "unknown";
  const fields = Array.from(
    document.querySelectorAll('textarea, input:not([type="hidden"]), [contenteditable="true"], [role="textbox"]'),
  ).filter((element) => {
    if (element.disabled || element.readOnly || element.getAttribute("aria-disabled") === "true") {
      return false;
    }
    const rect = element.getBoundingClientRect();
    return rect.width && rect.height;
  }).map((element) => {
    const labelledBy = (element.getAttribute("aria-labelledby") || "")
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent || "")
      .join(" ");
    const labels = Array.from(element.labels || []).map((label) => label.textContent || "").join(" ");
    const labelText = [
      element.getAttribute("placeholder"),
      element.getAttribute("aria-label"),
      element.getAttribute("name"),
      element.id,
      labels,
      labelledBy,
    ].filter(Boolean).join(" ").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").trim();
    return { element, labelText };
  });

  const descriptions = fields.filter(({ labelText }) =>
    /\bdescription\b|\bincident details\b|\bincident narrative\b/i.test(labelText),
  );
  const numbers = hasCallerNumber
    ? fields.filter(({ labelText }) => {
      if (/\bdescription\b/i.test(labelText)) return false;
      const labels = labelText
        .replace(/[^a-z0-9]+/gi, " ")
        .trim()
        .toLowerCase();
      return /^(?:(?:enter|input|your)\s+)*(?:(?:caller|contact)\s+)?(?:phone|mobile|telephone|number)(?:\s+(?:number|no))?$/.test(labels)
        || /^(?:caller\s+id|caller\s+phone|caller\s+number|contact\s+phone|contact\s+number)$/.test(labels);
    })
    : [];

  if (!descriptions.length) {
    return { error: "No visible field labeled Description was found on the IRS page." };
  }

  const descriptionChoices = selectedDescriptionIndex === null && descriptions.length > 1
    ? descriptions.map(({ element }, index) => {
        const label = element.getAttribute("aria-label") || element.getAttribute("placeholder") ||
          element.labels?.[0]?.textContent?.trim() || element.name || element.id;
        return label ? `${label.trim()} (${index + 1})` : `Description field ${index + 1}`;
      })
    : null;
  const numberChoices = selectedNumberIndex === null && numbers.length > 1
    ? numbers.map(({ element }, index) => {
        const label = element.getAttribute("aria-label") || element.getAttribute("placeholder") ||
          element.labels?.[0]?.textContent?.trim() || element.name || element.id;
        return label ? `${label.trim()} (${index + 1})` : `Caller number field ${index + 1}`;
      })
    : null;

  if (descriptionChoices || numberChoices) {
    return { descriptionChoices, numberChoices };
  }

  const descriptionField = descriptions[selectedDescriptionIndex ?? 0]?.element;
  if (!descriptionField) {
    return { error: "The selected description field is no longer available. Try again." };
  }
  const numberField = numbers[selectedNumberIndex ?? 0]?.element;
  if (numbers.length && !numberField) {
    return { error: "The selected caller-number field is no longer available. Try again." };
  }

  const setFieldValue = (element, value) => {
    if (element.isContentEditable || element.getAttribute("role") === "textbox") {
      element.textContent = value;
    } else {
      const prototype = element instanceof HTMLTextAreaElement
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, "value").set.call(element, value);
    }
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
    element.focus();
  };

  setFieldValue(descriptionField, text);
  if (numberField) {
    setFieldValue(numberField, cleanCallerNumber);
  }

  let warning = "";
  if (!hasCallerNumber) {
    warning = "no caller number was received from Linphone";
  } else if (!numberField) {
    warning = "no caller-number field was found";
  }
  return { ok: true, warning };
}
