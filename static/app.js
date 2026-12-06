const form = document.querySelector("#print-form");
const modeSelector = document.querySelector("#print-mode");
const textFields = document.querySelector("#text-fields");
const textField = document.querySelector("#text");
const characterCount = document.querySelector("#character-count");
const contentLabel = document.querySelector("#content-label");
const imageFields = document.querySelector("#image-fields");
const imageInput = document.querySelector("#image-input");
const cutAfterPrint = document.querySelector('[name="cut_after_print"]');
const copiesInput = document.querySelector('[name="copies"]');
const printButton = document.querySelector("#print-button");
const successToast = document.querySelector("#success-toast");
const errorModal = document.querySelector("#error-modal");
const errorMessage = document.querySelector("#error-message");
const closeErrorModal = document.querySelector("#close-error-modal");

if (
  form &&
  modeSelector &&
  textFields &&
  textField &&
  characterCount &&
  contentLabel &&
  imageFields &&
  imageInput &&
  cutAfterPrint &&
  copiesInput &&
  printButton &&
  successToast &&
  errorModal &&
  errorMessage &&
  closeErrorModal
) {
  const updateCharacterCount = () => {
    characterCount.textContent =
      `${Array.from(textField.value).length} / ${textField.maxLength}`;
  };
  const updatePrintMode = () => {
    const shoppingListMode = modeSelector.value === "shopping-list";
    const imageMode = modeSelector.value === "image";
    const qrMode = modeSelector.value === "qr";
    textFields.hidden = imageMode || shoppingListMode;
    imageFields.hidden = !imageMode;
    textField.disabled = imageMode || shoppingListMode;
    textField.required = !imageMode && !shoppingListMode;
    imageInput.disabled = !imageMode;
    imageInput.required = imageMode;
    printButton.disabled = shoppingListMode;
    contentLabel.textContent = qrMode ? "QR code content" : "Zettel";
    textField.placeholder = qrMode
      ? "Enter text or a URL for the QR code…"
      : "Write something to print…";
    updateCharacterCount();
  };
  let toastTimer;

  textField.addEventListener("input", updateCharacterCount);
  modeSelector.addEventListener("change", () => {
    if (modeSelector.value === "shopping-list") {
      window.location.assign(modeSelector.dataset.shoppingListUrl);
      return;
    }
    updatePrintMode();
  });
  closeErrorModal.addEventListener("click", () => errorModal.close());
  errorModal.addEventListener("close", () => {
    if (modeSelector.value === "image") {
      imageInput.focus();
    } else {
      textField.focus();
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const formData = new FormData(form);

    modeSelector.disabled = true;
    textField.disabled = true;
    imageInput.disabled = true;
    cutAfterPrint.disabled = true;
    copiesInput.disabled = true;
    printButton.disabled = true;
    printButton.textContent = "Printing…";
    successToast.hidden = true;
    clearTimeout(toastTimer);

    try {
      const response = await fetch(form.action, {
        method: form.method,
        body: formData,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const result = await response.json();

      if (!response.ok) {
        throw new Error(result.error || "Could not print your note.");
      }

      form.reset();
      updatePrintMode();
      successToast.textContent = result.message || "Your note was printed.";
      successToast.hidden = false;
      toastTimer = setTimeout(() => {
        successToast.hidden = true;
      }, 3500);
    } catch (error) {
      errorMessage.textContent = error instanceof Error
        ? error.message
        : "Could not print your note.";
      errorModal.showModal();
    } finally {
      modeSelector.disabled = false;
      cutAfterPrint.disabled = false;
      copiesInput.disabled = false;
      printButton.disabled = false;
      updatePrintMode();
      printButton.textContent = "Print";
    }
  });

  updatePrintMode();
}
