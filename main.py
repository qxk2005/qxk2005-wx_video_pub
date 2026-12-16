cookies = 'sessionid=YOUR_SESSION_ID; wxuin=YOUR_WXUIN'





# 首页 https://channels.weixin.qq.com/platform

# 创建视频 https://channels.weixin.qq.com/platform/post/create

# 创建图文 https://channels.weixin.qq.com/platform/post/finderNewLifeCreate


if __name__ == "__main__":

    from channels_publisher import ChannelsPublisher, find_default_video, logger, setup_logging



    setup_logging()

    publisher = ChannelsPublisher(cookie=cookies)

    # bgms = publisher.get_bgm_list()

    # print(bgms)


    # ---- 图文发布：本地路径或 http(s) URL 均可 ----
    publisher.publish_images(

        # image_paths=[r"finder_video_img.jpeg"],

        image_paths=[
            "https://niushi.pindajituan.com/geo/20250919/8899E5902F7405C4F68A05E6DDA809BC.jpeg", 
            "https://niushi.pindajituan.com/geo/20250919/8899E5902F7405C4F68A05E6DDA809BC.jpeg"
        ],

        title="图文测试标题",

        description="接口发布图文测试",

        topics=["测试"],

        location="咖啡厅",

        schedule="1786330435",

        # 配乐：listenId 或 musicSid，可用 publisher.get_bgm_list() 查询
        music_id="337864805",

    )



    # ---- 视频发布（需要时取消注释；video/cover 支持本地或 URL）----

    # video = find_default_video()

    # logger.info("视频: %s", video)

    # publisher.publish(

    #     video_path=video,  # 或 "https://xxx.com/a.mp4"

    #     description="《狼和七只小羊》最贴近现实的一个结局",

    #     short_title="狼和七只小羊结局",

    #     topics=["故事", "动画"],

    #     cover_path=r"finder_video_img.jpeg",  # 或封面 URL

    #     location="咖啡厅",

    #     schedule=None,

    #     wait_clip=True,

    # )

