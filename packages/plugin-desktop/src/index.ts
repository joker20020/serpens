import {invoke, type InvokeOptions} from "@serpens-app/api/core"
import {listen, type EventHandler} from "@serpens-app/api/event"
import {onOpen, type Activation} from "@serpens-app/api/activation"

type Reply<T> = {ok: boolean; code: string; value: T}
type Changed = {key:string; operation:"set"|"delete"}
type HTTPResult = {status: number; text: string}
type Transfer = {status: number; bytes: number}
type Status = {enabled: boolean}
type Selection = {path: string | null}

async function call<T = void>(operation: string, scope: string, params: object = {}, options?: InvokeOptions) {
  const result = await invoke<Reply<T>>(operation, {scope, params}, options)
  if (!result.ok) throw new Error(result.code)
  return result.value
}

function subscribe<T>(event: string, scope: string, handler: EventHandler<T>) {
  return listen<{scope:string; value:T}>(event, {scope}, update => handler(update.value))
}

export const cli = {
  schema: () => call<{arguments:string[]}>("cli.schema", "launch"),
  onArguments: (handler: EventHandler<{requestId:string; argv:string[]}>) =>
    listen<{value:string; requestId:string}>("cli.arguments", {route:"launch"},
      ({value,requestId}) => handler({requestId, argv: JSON.parse(value)})),
}
export const singleInstance = {
  status: () => call<Status & {target:string}>("singleinstance.status", "launch"),
  onActivate: (handler:EventHandler<{requestId:string}>) =>
    listen<{requestId:string}>("singleinstance.activated", {route:"launch"}, handler),
}
export const deepLink = {
  routes: (route: string) => call<{schemes:string[]}>("deeplink.routes", route),
  validate: (route: string, url: string) => call<{matched:boolean}>("deeplink.validate", route, {url}),
  onOpen: (route: string, handler: EventHandler<Activation<"url">>) => onOpen("url", route, handler),
}
export const autostart = {
  status: () => call<Status>("autostart.status", "app"),
  enable: () => call<Status>("autostart.enable", "app"),
  disable: () => call<Status>("autostart.disable", "app"),
}
export const process = {
  exit: () => call("process.exit", "app"),
  restart: () => call("process.restart", "app"),
}
export const dialog = {
  open: (id: string) => call<Selection>("dialog.open", id),
  save: (id: string) => call<Selection>("dialog.save", id),
  confirm: (id: string) => call<{accepted:boolean}>("dialog.confirm", id),
}
export const clipboard = {
  readText: () => call<{text:string}>("clipboard.read", "text"),
  writeText: (text:string) => call("clipboard.write", "text", {text}),
  writeImage: (png:string) => call("clipboard.image", "image", {png}),
  readImage: () => call<{png:string}>("clipboard.paste", "image"),
}
export const opener = {
  open: (id:string) => call("opener.open", id),
  reveal: (id:string) => call("opener.reveal", id),
}
type Point = {x:number; y:number}
export const positioner = {
  move: (label:string, horizontal:"left"|"center"|"right", vertical:"top"|"center"|"bottom",
         relative?:Point & {width:number; height:number}) =>
    call<Point>("positioner.position", label, {horizontal,vertical,relative}),
}
export const windowState = {
  save: (label:string) => call("windowstate.save", label),
  restore: (label:string) => call<Point & {width:number; height:number; maximized:boolean}>("windowstate.restore", label),
}
export const fs = {
  read: (scope:string, path:string, binary=false) => call<{data:string}>("fs.read", scope, {path,binary}),
  write: (scope:string, path:string, data:string, binary=false) =>
    call<{bytes:number}>("fs.write", scope, {path,data,binary}),
  list: (scope:string, path="") => call<{entries:string[]}>("fs.list", scope, {path}),
  mkdir: (scope:string, path:string) => call("fs.mkdir", scope, {path}),
  remove: (scope:string, path:string) => call("fs.remove", scope, {path}),
  watch: (scope:string, path:string) => call("fs.watch", scope, {path}),
  unwatch: (scope:string, path:string) => call("fs.unwatch", scope, {path}),
  onChange: (scope:string, handler:EventHandler<{path:string; exists:boolean}>) =>
    subscribe("fs.changed", scope, handler),
}
export const persistedScope = {
  status: (scope:string) => call<{approved:boolean}>("persistedscope.status", scope),
  revoke: (scope:string) => call<{approved:boolean}>("persistedscope.revoke", scope),
}

function records(name:"store"|"stronghold") {
  return {
    get: <T = unknown>(scope:string, key:string) =>
      call<{data:T|null; found:boolean}>(name+".get", scope, {key}),
    set: (scope:string, key:string, value:unknown) => call(name+".set", scope, {key,value}),
    delete: (scope:string, key:string) => call(name+".delete", scope, {key}),
  }
}
export const store = {
  ...records("store"),
  keys: (scope:string) => call<{keys:string[]}>("store.keys", scope),
  onChange: (scope:string, handler:EventHandler<Changed>) => subscribe("store.changed", scope, handler),
}
export const stronghold = {
  ...records("stronghold"),
  lock: (scope:string) => call("stronghold.lock", scope),
  status: (scope:string) => call<{locked:boolean}>("stronghold.status", scope),
}
export const sql = {
  execute: (name:string, params:(number|string|null)[] = [], options?:InvokeOptions) =>
    call<{columns:string[]; rows:unknown[][]; changes:number}>("sql.execute", name, {params}, options),
}
export const http = {
  get: (name:string, options?:InvokeOptions) => call<HTTPResult>("http.get", name, {}, options),
  post: (name:string, body:string, options?:InvokeOptions) => call<HTTPResult>("http.post", name, {body}, options),
}
export const transfer = {
  upload: (name:string, data?:string, options?:InvokeOptions) =>
    call<Transfer>("upload.upload", name, data === undefined ? {} : {data}, options),
  download: (name:string, options?:InvokeOptions) => call<Transfer>("upload.download", name, {}, options),
  onProgress: (name:string, handler:EventHandler<{done:number; total:number}>) =>
    subscribe("upload.progress", name, handler),
}
export const websocket = {
  connect: (name:string) => call("websocket.connect", name),
  send: (name:string, text:string) => call<{bytes:number}>("websocket.send", name, {text}),
  receive: (name:string, options?:InvokeOptions) =>
    call<{binary:boolean; data:string}>("websocket.receive", name, {}, options),
  close: (name:string) => call("websocket.disconnect", name),
}
export const localhost = {
  start: (name:string) => call<{origin:string}>("localhost.start", name),
  stop: (name:string) => call("localhost.stop", name),
}
export const os = {
  info: (name:"system"|"release"|"version"|"arch") => call<{data:string}>("os.info", name),
}
export const geolocation = {
  request: () => call<{state:string}>("geolocation.request", "current"),
  position: () => call<{latitude:number; longitude:number; accuracy:number}>("geolocation.position", "current"),
}
export const log = {
  write: (scope:string, level:"INFO"|"WARNING"|"ERROR", message:string) =>
    call("log.write", scope, {level,message}),
}
export const shell = {
  run: (name:string, options?:InvokeOptions) => call<{exitCode:number}>("shell.run", name, {}, options),
}

export interface UpdateResult {
  state: string
  version: string
  error: string
  notes: string
  /** Available with serpens-updater >= 0.1.1. Only state "ready" permits installation. */
  stage?: "" | "check" | "verify_manifest" | "download" | "retry" | "verify_download" | "install"
  reason?: string
  httpStatus?: number
  retryable?: boolean
  downloadedBytes?: number
  totalBytes?: number
}
/** Change events include the subscribed channel alongside the update status. */
export interface UpdateEvent extends UpdateResult {
  channel: string
}
export const updater = {
  status: (channel:string) => invoke<UpdateResult>("updater.status", {channel}),
  check: (channel:string, options?:InvokeOptions) => invoke<UpdateResult>("updater.check", {channel}, options),
  download: (channel:string, options?:InvokeOptions) => invoke<UpdateResult>("updater.download", {channel}, options),
  install: (channel:string, version:string) => invoke<UpdateResult>("updater.install", {channel,version}),
  onChange: (channel:string, handler:EventHandler<UpdateEvent>) => listen("updater.changed", {channel}, handler),
}
