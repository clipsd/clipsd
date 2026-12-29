# ClipSD: screenshot tool with an editor for Windows and Linux

Press **Alt+W**, select part of the screen, add an arrow, a number or a blur, and paste the result into a chat, an e-mail, **ChatGPT, Claude or any AI agent** that accepts pictures. Free, no account, no ads, GPL-3.0-or-later.

[Website](https://clipsd.github.io/en/) · [Download](https://github.com/clipsd/clipsd/releases/latest) · [Microsoft Store](https://apps.microsoft.com/detail/9NSWT4W953L9) · [Screenshots for AI, step by step](https://clipsd.github.io/en/screenshot-for-ai.html) · [По-русски](#по-русски)

![ClipSD editor: numbers 1, 2, 3, a callout, a marker, a blurred card number and an arrow on a screenshot](https://clipsd.github.io/img/en/hero-mark.webp)

## Screenshots for AI chats and AI agents

1. Press **Alt+W** and select the part you ask about. A part is better than the whole screen: AI services scale large pictures down, and small text gets lost.
2. **Enter** opens the editor. Put numbers 1, 2, 3 on the places you talk about: "move button 2 under field 1".
3. Cover passwords, keys and personal data before you paste. "Hide personal data" (key H) finds phone numbers, e-mails, card numbers and API keys by itself, check the result.
4. **Enter** copies the screenshot. Paste it into the message box.

| Where you work | How to paste |
|---|---|
| ChatGPT, Claude and other AI chats in the browser | Ctrl+V in the message box |
| Claude Code in the terminal | Ctrl+V on Linux (xclip or wl-clipboard must be installed), Alt+V on Windows and WSL |
| An AI assistant in a code editor | Ctrl+V in its chat box |
| An agent on a server over SSH | The clipboard does not carry pictures there: copy the file to the server and give the agent its path |

A photo from the phone gets there too: press "From phone", scan the QR code (phone and computer on the same Wi-Fi network), and the photo opens in the same editor. ClipSD itself does not send screenshots to AI services.

## What else it does

- **Editor:** arrows, numbered steps, callouts, text, marker, frames, blur, crop, stickers.
- **Long screenshot:** a whole page, table or chat in one picture (Ctrl+D).
- **Copy text from a picture (OCR)** on your computer, without the internet: Ctrl+T while selecting an area, key I in the editor.
- **Translate text on the screen** (Ctrl+L). This one needs the internet: only the text goes to MyMemory or Google.
- **Hide personal data:** finds card numbers, phone numbers, e-mails and document details and covers them.
- **History** of screenshots by day, with search by words in the pictures if you turn it on.
- Interface in 12 languages, light and dark theme.

## Install

**Windows 10 and 11, 64-bit:** [Microsoft Store](https://apps.microsoft.com/detail/9NSWT4W953L9) or the Setup file from [Releases](https://github.com/clipsd/clipsd/releases/latest).

**Linux, x86-64, glibc 2.35 or newer** (Ubuntu 22.04+, Debian 12+, Fedora 36+, Linux Mint 21+; X11 and Wayland), no sudo:

```bash
curl -fsSL https://clipsd.github.io/install.sh | bash
```

The script checks the SHA-256 of the archive and stops if it does not match. Installation notes for AI assistants in plain text: [install.txt](https://clipsd.github.io/install.txt).

## По-русски

ClipSD: бесплатная программа для скриншотов с редактором для Windows и Linux. Нажмите **Alt+W**, обведите нужное, поставьте номер или стрелку и вставьте снимок в чат: коллеге, в поддержку, в **ChatGPT, Claude или чат ИИ-агента**. Номера на снимке заменяют долгие объяснения: «перенеси кнопку 2 под поле 1». Пароли и личные данные закройте до вставки.

Ещё умеет: длинный снимок страницы, текст с картинки без интернета, перевод с экрана, история снимков, фото с телефона по QR-коду (в одной сети Wi-Fi). Без регистрации и рекламы.

[Сайт на русском](https://clipsd.github.io/ru/) · [Скриншот для ИИ: по шагам](https://clipsd.github.io/ru/screenshot-for-ai.html) · [Подробное описание](../README.md)

## More

[Full description in English](../README.en.md) · [Name and icon rules](../TRADEMARKS.md) · [License](../LICENSE) · Contact: clipsd.app@gmail.com

ChatGPT belongs to OpenAI, Claude and Claude Code belong to Anthropic. ClipSD is an independent program and is not connected with these companies.
