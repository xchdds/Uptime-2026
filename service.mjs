import { compute } from "@prisma/composer-prisma-cloud";
import node from "@prisma/composer/node";
import { field, secretString } from "@prisma/composer/arktype";
import { type } from "arktype";

// The service declaration the app's entry (dist/server.mjs) imports to read
// its port, its input and its dependencies. The build copies this file into
// dist/ beside the entry, so it ships with the build output.
export default compute({
  name: "web",
  deps: {},
  build: node({
    module: import.meta.url,
    // The build output is a directory tree (entry + declaration + the Python
    // app + vendored packages); copy it verbatim.
    dir: "./dist",
    entry: "server.mjs",
    // The build copies files instead of bundling, so the declaration's
    // imports resolve against the installed packages; deploy stages them.
    dependencies: "external",
  }),
  input: type({
    secretKey: secretString().optional(),
    telegramBotToken: secretString().optional(),
    telegramChatId: field(type("string")).optional(),
  }),
});
