"""Small closed set of browser requests. Paths, executables and runtime flags stay on the host."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Request(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    revision: str = Field(min_length=1, max_length=80)


class Pick(Request):
    action: Literal["pick"]
    kind: Literal["image", "observer", "game", "adb", "mirror", "config", "folder", "sdk", "kvm", "enImage", "enGame", "obb", "mumu", "mumuGuest"]


class ImportBundle(Request):
    action: Literal["import"]
    name: str = Field(min_length=1, max_length=32)


class Switch(Request):
    action: Literal["switch", "deleteProfile"]
    id: str = Field(pattern=r"^[a-f0-9]{16}$")


class Detect(Request):
    action: Literal["detect"]
    distro: str = Field(default="", max_length=101)


class Create(Request):
    action: Literal["create"]
    name: str = Field(min_length=1, max_length=32)
    mode: Literal["adb", "new", "existing"]
    server: str = Field(default="disabled", max_length=80)
    serial: str = Field(default="", max_length=40)
    port: int = Field(default=5556, ge=1024, le=65535)
    project: str = Field(default="", max_length=48)
    distro: str = Field(default="", max_length=101)
    cleanup: bool = True
    importId: str = Field(default="", max_length=48)
    connect: bool = True
    useInstalled: bool = False


class Edit(Request):
    action: Literal["edit"]
    name: str | None = Field(default=None, min_length=1, max_length=32)
    server: str | None = Field(default=None, max_length=80)
    cleanup: bool | None = None
    serial: str | None = Field(default=None, max_length=40)
    port: int | None = Field(default=None, ge=1024, le=65535)


class Notification(Request):
    action: Literal["notify"]
    value: str = Field(max_length=12288)


class Operation(Request):
    action: Literal["scan", "prepare", "check", "benchmark", "initialize", "startDevice", "stopDevice", "launch", "login", "enterGame"]


class Cancel(Request):
    action: Literal["cancelLogin"]
    id: str = Field(pattern=r"^[a-f0-9]{16}$")


ID = Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")]
Name = Annotated[str, Field(min_length=1, max_length=32)]


class Template(Request):
    action: Literal["template"]
    name: Name
    mode: Literal["default", "import", "copy"] = "default"
    source: ID | None = None
    importId: str = Field(default="", max_length=48)


class Bind(Request):
    action: Literal["bind"]
    device: ID | None = None
    serial: str = Field(default="", max_length=40)
    server: str = Field(default="disabled", max_length=80)
    client: Literal["auto", "cn", "en"] = "auto"
    autoStart: bool = True
    cleanup: bool = False


class Inventory(Request):
    action: Literal["inventory"]
    distro: str = Field(default="", max_length=101)


class AddDevice(Request):
    image: Literal["auto", "standard", "translated"] = "auto"
    action: Literal["machine"]
    kind: Literal["adb", "mumu", "avd", "kvm", "redroid", "project"]
    name: Name
    client: Literal["auto", "cn", "en"] = "cn"
    serial: str = Field(default="", max_length=40)
    index: int | None = Field(default=None, ge=0, le=65535)
    distro: str = Field(default="", max_length=101)
    port: int | None = Field(default=None, ge=1024, le=65535)
    project: str = Field(default="", max_length=48)
    folder: str = Field(default="", max_length=48)
    game: bool = False
    downloadSdk: bool = False
    source: ID | None = None
    reuse: bool = False
    null: bool = False


class Manage(Request):
    client: Literal["cn", "en"] | None = None
    action: Literal["manage"]
    target: ID
    operation: Literal["start", "stop", "restart", "check", "benchmark", "launch", "mirror", "login", "finishLogin",
                       "enterGame", "enable", "restore", "installGame", "importGame", "resources", "prepare", "forget", "copyUpgrade"]
    source: ID | None = None


class Incoming(Request):
    action: Literal["incoming"]
    kind: Literal["observer", "game", "enGame", "obb", "image", "enImage"]
    token: str = Field(pattern="^[a-f0-9]{24}$")


class ProfileUpload(Request):
    action: Literal["uploadConfig"]
    name: str = Field(min_length=1, max_length=128)
    data: dict


class Download(Request):
    action: Literal["download"]
    kind: Literal["game", "enGame", "mirror", "sdk"]


COMMAND = TypeAdapter(Annotated[Cancel | Pick | ImportBundle | Switch | Detect | Create | Edit | Notification | Operation
                                | Template | Bind | Inventory | AddDevice | Manage | Download | Incoming | ProfileUpload, Field(discriminator="action")])
