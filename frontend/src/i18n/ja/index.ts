import type { RawDict } from "../en";
import agentForm from "./agentForm";
import agents from "./agents";
import auth from "./auth";
import board from "./board";
import chat from "./chat";
import composer from "./composer";
import common from "./common";
import console from "./console";
import filters from "./filters";
import inbox from "./inbox";
import insights from "./insights";
import issues from "./issues";
import iterations from "./iterations";
import members from "./members";
import org from "./org";
import project from "./project";
import runs from "./runs";
import routes from "./routes";
import search from "./search";
import settings from "./settings";
import shell from "./shell";
import skills from "./skills";
import sync from "./sync";
import thread from "./thread";
import views from "./views";
import voice from "./voice";

/** 日本語 (lazy chunk). `satisfies` catches missing keys, extra keys and wrong parameter types. */
export default {
  lang: "ja",
  common,
  auth,
  shell,
  routes,
  sync,
  issues,
  iterations,
  org,
  console,
  inbox,
  search,
  settings,
  members,
  agents,
  agentForm,
  runs,
  chat,
  composer,
  voice,
  skills,
  thread,
  board,
  filters,
  views,
  project,
  insights,
} satisfies RawDict;
