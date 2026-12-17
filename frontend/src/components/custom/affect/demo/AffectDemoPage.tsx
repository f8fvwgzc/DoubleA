/*
 * /dev/affect – preview of the affectUI ports (dev builds only, see app/routes.tsx).
 * The components are SolidJS ports of free affectUI items (MIT, Copyright (c) 2026 Florian Höller (adfects)),
 * see ../LICENSE. Sample data is DoubleA's own.
 */
import { Tabs, TabsContent, TabsList, TabsTrigger } from "~/components/ui/tabs";
import { usePageMeta } from "~/lib/page-meta";
import { ActivityDemo } from "./ActivityDemo";
import { CardsDemo } from "./CardsDemo";
import { NavDemo } from "./NavDemo";
import { PrimitivesDemo } from "./PrimitivesDemo";

export default function AffectDemoPage() {
  usePageMeta(() => ({ title: "affectUI ports", crumbs: [{ label: "Dev" }] }));
  return (
    <div class="mx-auto flex w-full max-w-5xl flex-col gap-4 p-6">
      <header class="flex flex-col gap-1">
        <h1 class="text-lg font-semibold">affectUI ports</h1>
        <p class="text-sm text-muted-foreground">
          Free{" "}
          <a href="https://www.affectui.com" target="_blank" rel="noreferrer" class="underline">
            affectUI
          </a>{" "}
          components rewritten in SolidJS. MIT licence, see components/custom/affect/LICENSE.
        </p>
      </header>
      <Tabs defaultValue="primitives">
        <TabsList>
          <TabsTrigger value="primitives">Primitives</TabsTrigger>
          <TabsTrigger value="nav">Navigation</TabsTrigger>
          <TabsTrigger value="activity">Activity</TabsTrigger>
          <TabsTrigger value="cards">Cards & data</TabsTrigger>
        </TabsList>
        <TabsContent value="primitives">
          <PrimitivesDemo />
        </TabsContent>
        <TabsContent value="nav">
          <NavDemo />
        </TabsContent>
        <TabsContent value="activity">
          <ActivityDemo />
        </TabsContent>
        <TabsContent value="cards">
          <CardsDemo />
        </TabsContent>
      </Tabs>
    </div>
  );
}
