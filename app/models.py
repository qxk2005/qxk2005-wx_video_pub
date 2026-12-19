from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field


class AccountCreateRequest(BaseModel):
    cookie: str = Field(..., min_length=5, description="视频号助手 Cookie 字符串")
    name: Optional[str] = Field(None, description="自定义账号备注名称")
    is_default: bool = Field(False, description="是否设为默认账号")


class AccountUpdateRequest(BaseModel):
    name: Optional[str] = None
    cookie: Optional[str] = None
    is_default: Optional[bool] = None


class AccountResponse(BaseModel):
    id: str
    name: str
    finder_username: str = ""
    nickname: str = ""
    avatar_url: str = ""
    is_default: bool = False
    status: str = "unknown"
    last_checked_at: Optional[str] = None
    created_at: str
    updated_at: str
    cookie_preview: str = ""


class DraftPayload(BaseModel):
    account_id: Optional[str] = None
    media_type: Literal["video", "images"]
    title: str = ""
    short_title: str = ""
    description: str = ""
    topics: List[str] = Field(default_factory=list)
    video_path: Optional[str] = None
    cover_path: Optional[str] = None
    image_paths: List[str] = Field(default_factory=list)
    location: Optional[Union[str, bool, Dict[str, Any]]] = None
    schedule: Optional[Union[str, int, float]] = None
    music_id: Optional[str] = None
    wait_clip: bool = True
    ai_generated: bool = True
    declaration_tag_type: Optional[int] = None
    repost_source: Optional[str] = None
    original: bool = False
    original_type: Optional[int] = None
    source: Literal["webui", "mcp"] = "webui"
    status: Literal["draft", "pending_approval"] = "draft"


class DraftUpdateRequest(BaseModel):
    account_id: Optional[str] = None
    title: Optional[str] = None
    short_title: Optional[str] = None
    description: Optional[str] = None
    topics: Optional[List[str]] = None
    video_path: Optional[str] = None
    cover_path: Optional[str] = None
    image_paths: Optional[List[str]] = None
    location: Optional[Union[str, bool, Dict[str, Any]]] = None
    schedule: Optional[Union[str, int, float]] = None
    music_id: Optional[str] = None
    wait_clip: Optional[bool] = None
    ai_generated: Optional[bool] = None
    declaration_tag_type: Optional[int] = None
    repost_source: Optional[str] = None
    original: Optional[bool] = None
    original_type: Optional[int] = None
    status: Optional[str] = None


class PublishVideoRequest(BaseModel):
    account_id: Optional[str] = None
    video_path: str = Field(..., min_length=1, description="本地视频路径或 http(s) URL")
    description: str = ""
    short_title: str = ""
    topics: List[str] = Field(default_factory=list)
    cover_path: Optional[str] = None
    location: Optional[Union[str, bool, Dict[str, Any]]] = None
    schedule: Optional[Union[str, int, float]] = None
    wait_clip: bool = True
    ai_generated: bool = True
    declaration_tag_type: Optional[int] = None
    repost_source: Optional[str] = None
    original: bool = False
    original_type: Optional[int] = None
    draft_id: Optional[str] = None
    source: Literal["webui", "mcp"] = "webui"


class PublishImagesRequest(BaseModel):
    account_id: Optional[str] = None
    image_paths: List[str] = Field(..., min_length=1, description="图片本地路径或 URL 列表")
    title: str = Field(..., min_length=1, description="图文标题（必填，≤22字）")
    description: str = ""
    topics: List[str] = Field(default_factory=list)
    location: Optional[Union[str, bool, Dict[str, Any]]] = None
    schedule: Optional[Union[str, int, float]] = None
    music_id: Optional[str] = None
    ai_generated: bool = True
    declaration_tag_type: Optional[int] = None
    repost_source: Optional[str] = None
    original: bool = False
    original_type: Optional[int] = None
    draft_id: Optional[str] = None
    source: Literal["webui", "mcp"] = "webui"


class PostVisibleUpdateRequest(BaseModel):
    account_id: Optional[str] = None
    export_id: str
    visible_type: Literal[1, 2, 3] = Field(..., description="1=公开, 2=仅粉丝, 3=仅自己")


class PostShortLinkRequest(BaseModel):
    account_id: Optional[str] = None
    export_id: str
    nonce_id: str


class SettingsUpdateRequest(BaseModel):
    require_approval_for_mcp: Optional[bool] = None
