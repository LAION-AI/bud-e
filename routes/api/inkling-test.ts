import type { Handlers } from "$fresh/server.ts";
import { inklingTestChat } from "../../utils/inklingTestServer.ts";

export const handler: Handlers = { POST: inklingTestChat };
