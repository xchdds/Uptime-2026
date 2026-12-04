import { appRoot } from "@prisma/composer";
import { variable } from "@prisma/composer-prisma-cloud";
import web from "./service.mjs";

export default appRoot("uptime-2026", ({ provision }) => {
  const secretKey = provision(variable.secret({ name: "SECRET_KEY" })); // Signs the Flask session cookies.
  const telegramBotToken = provision(variable.secret({ name: "TELEGRAM_BOT_TOKEN" })); // Token of the Telegram bot that sends monitor alerts.
  const telegramChatId = provision(variable({ name: "TELEGRAM_CHAT_ID" })); // Telegram chat that receives the monitor alerts.

  provision(web, {
    input: { secretKey, telegramBotToken, telegramChatId },
  });
});
