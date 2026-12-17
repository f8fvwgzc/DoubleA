import defaultMdxComponents from 'fumadocs-ui/mdx';
import { Accordion, Accordions } from 'fumadocs-ui/components/accordion';
import { Step, Steps } from 'fumadocs-ui/components/steps';
import { Tab, Tabs } from 'fumadocs-ui/components/tabs';
import { TypeTable } from 'fumadocs-ui/components/type-table';
import { File, Files, Folder } from 'fumadocs-ui/components/files';
import type { MDXComponents } from 'mdx/types';
import { Mermaid } from './mermaid';
import { Status, StatusLegend } from './status';
import { Src, Sources } from './src';
import { Fact, RpcParams, RpcTable } from './rpc';
import { Kbd } from './affect/kbd';
import { Checklist } from './affect/checklist';
import { RestIndex } from './rest-index';

export function getMDXComponents(components?: MDXComponents) {
  return {
    ...defaultMdxComponents,
    Accordion,
    Accordions,
    Step,
    Steps,
    Tab,
    Tabs,
    TypeTable,
    File,
    Files,
    Folder,
    Mermaid,
    Status,
    StatusLegend,
    Src,
    Sources,
    RpcTable,
    RpcParams,
    Fact,
    Kbd,
    Checklist,
    RestIndex,
    ...components,
  } satisfies MDXComponents;
}

export const useMDXComponents = getMDXComponents;

declare global {
  type MDXProvidedComponents = ReturnType<typeof getMDXComponents>;
}
