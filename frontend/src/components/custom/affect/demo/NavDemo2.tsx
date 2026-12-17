/*
 * Demo of the ported affectUI navigation components, part 2 (/dev/affect). Sample data is DoubleA's own.
 */
import { createSignal } from "solid-js";
import { FileText, Folder, FolderOpen, Hash, Kanban, Settings, Users } from "lucide-solid";
import { toast } from "~/components/ui/sonner";
import { ProfileMenu } from "../components/ProfileMenu";
import { TreeView, type TreeNode } from "../components/TreeView";
import { DemoSection } from "./DemoSection";

/** Fresh icons per node – a Solid element can only sit in one place */
const folder = () => ({ icon: <Folder />, openIcon: <FolderOpen /> });

const makeTree = (): TreeNode[] => [
  {
    id: "eng",
    label: "Engineering",
    icon: <Users />,
    meta: "ENG",
    children: [
      {
        id: "platform",
        label: "Platform",
        ...folder(),
        meta: "12",
        children: [
          { id: "eng-142", label: "ENG-142 Fix login redirect loop", icon: <Hash /> },
          { id: "eng-151", label: "ENG-151 Cache issue list in IndexedDB", icon: <Hash /> },
          { id: "eng-157", label: "ENG-157 Board drag and drop", icon: <Hash />, disabled: true },
        ],
      },
      {
        id: "web",
        label: "Web app",
        ...folder(),
        meta: "4",
        children: [
          { id: "eng-160", label: "ENG-160 Dark mode for the board", icon: <Hash /> },
          { id: "spec", label: "Board spec", icon: <FileText /> },
        ],
      },
      { id: "archive", label: "Archive", ...folder(), children: [] },
    ],
  },
  {
    id: "design",
    label: "Design",
    icon: <Users />,
    meta: "DES",
    children: [
      { id: "des-21", label: "DES-21 New issue icons", icon: <Hash /> },
      { id: "des-24", label: "DES-24 Empty states for the inbox", icon: <Hash /> },
    ],
  },
  { id: "roadmap", label: "Roadmap", icon: <Kanban /> },
];

export function NavDemo2() {
  const [selected, setSelected] = createSignal<string | null>("eng-142");
  const [expanded, setExpanded] = createSignal<string[]>(["eng", "platform"]);
  const tree = makeTree();
  const small: TreeNode[] = [
    {
      id: "design",
      label: "Design",
      ...folder(),
      children: [{ id: "des-21", label: "DES-21 New issue icons" }],
    },
    { id: "ops", label: "Operations", ...folder(), children: [] },
  ];

  return (
    <>
      <DemoSection title="Profile menu" slug="profile-menu">
        <div class="flex flex-wrap items-start gap-8">
          <ProfileMenu
            name="Mara Lindqvist"
            email="mara@doublea.test"
            setup={{
              done: 3,
              total: 5,
              next: "Connect your calendar",
              onContinue: () => toast("Open setup"),
            }}
          />
          <ProfileMenu
            name="Jonas Weber"
            email="jonas.weber@doublea.test"
            placement="right-start"
            items={[
              {
                id: "settings",
                label: "Settings",
                icon: <Settings />,
                onSelect: () => toast("Open settings"),
              },
              {
                id: "teams",
                label: "Switch team",
                icon: <Users />,
                badge: "2",
                onSelect: () => toast("Switch team"),
              },
            ]}
          />
        </div>
      </DemoSection>

      <DemoSection title="Tree view" slug="tree-view">
        <div class="flex w-full flex-wrap items-start gap-8">
          <div class="w-72">
            <TreeView
              aria-label="Teams and projects"
              items={tree}
              expanded={expanded()}
              onExpandedChange={setExpanded}
              selected={selected()}
              onSelect={(id) => setSelected(id)}
            />
            <p class="px-1.5 pt-2 text-xs text-muted-foreground">Selected: {selected() ?? "none"}</p>
          </div>
          <div class="w-64">
            <TreeView
              aria-label="Projects without guides"
              guides={false}
              defaultExpanded={["design"]}
              emptyText="No issues"
              items={small}
            />
          </div>
        </div>
      </DemoSection>
    </>
  );
}
