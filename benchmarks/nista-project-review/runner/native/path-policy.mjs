// Only a permission hook: native tool definitions, outputs and prompts stay intact.
import { realpath } from 'node:fs/promises';
import { dirname, isAbsolute, resolve } from 'node:path';

export const name = 'native-workspace-permission';
export const inject = ['tools'];
const root = '/work';
const contained = path => path === root || path.startsWith(root + '/');

async function check(path) {
  if (typeof path !== 'string' || !path.trim()) return;
  let target = resolve(root, path);
  if (!contained(target)) throw new Error('Path is outside the isolated workspace');
  // Resolve existing ancestors too, so links and not-yet-created targets are fenced.
  while (true) {
    try {
      if (!contained(await realpath(target))) throw new Error('Path escapes the isolated workspace');
      return;
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      const parent = dirname(target);
      if (parent === target) throw new Error('Cannot resolve workspace containment');
      target = parent;
    }
  }
}

export function apply(ctx) {
  ctx.on('tools/execute', async (exec, next) => {
    try {
      const args = exec.arguments ?? {};
      for (const key of ['file_path', 'path', 'cwd', 'workdir', 'directory', 'root']) {
        if (key in args) await check(args[key]);
      }
      if (Array.isArray(args.paths)) for (const path of args.paths) await check(path);
      if (exec.name === 'glob' && typeof args.pattern === 'string' &&
          (isAbsolute(args.pattern) || args.pattern.split('/').includes('..'))) {
        throw new Error('Glob pattern is outside the isolated workspace');
      }
      if (args.sandbox_permissions === 'danger-full-access') {
        throw new Error('Permission escalation is unavailable in this isolated run');
      }
      return await next();
    } catch (error) {
      throw error;
    }
  });
}
