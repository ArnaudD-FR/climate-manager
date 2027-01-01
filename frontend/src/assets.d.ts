// SPDX-License-Identifier: MIT
/** Files that Vite inlines as data URIs. */
declare module "*.svg?inline" {
  const url: string;
  export default url;
}
