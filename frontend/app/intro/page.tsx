<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>拾忆 · Shiyi - 产品介绍</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }

        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            overflow-x: hidden;
        }

        .slide {
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            padding: 60px 20px;
            position: relative;
        }

        .slide-1 {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        }

        .slide-2 {
            background: linear-gradient(135deg, #f093fb 0%, #f5576c 100%);
        }

        .slide-3 {
            background: linear-gradient(135deg, #4facfe 0%, #00f2fe 100%);
        }

        .slide-4 {
            background: linear-gradient(135deg, #43e97b 0%, #38f9d7 100%);
        }

        .slide-5 {
            background: linear-gradient(135deg, #fa709a 0%, #fee140 100%);
        }

        .slide-6 {
            background: linear-gradient(135deg, #a8edea 0%, #fed6e3 100%);
            color: #333;
        }

        h1 {
            font-size: 4rem;
            font-weight: 700;
            margin-bottom: 20px;
            text-align: center;
            text-shadow: 2px 2px 4px rgba(0,0,0,0.2);
            animation: fadeInUp 1s ease-out;
        }

        h2 {
            font-size: 2.5rem;
            font-weight: 600;
            margin-bottom: 30px;
            text-align: center;
            animation: fadeInUp 1s ease-out;
        }

        .subtitle {
            font-size: 1.5rem;
            text-align: center;
            max-width: 800px;
            line-height: 1.8;
            opacity: 0.9;
            animation: fadeInUp 1.2s ease-out;
        }

        .tagline {
            font-size: 3rem;
            font-weight: 300;
            margin-bottom: 20px;
            animation: fadeInUp 1s ease-out;
        }

        .features {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 30px;
            max-width: 1200px;
            margin: 40px 0;
        }

        .feature {
            background: rgba(255, 255, 255, 0.2);
            backdrop-filter: blur(10px);
            border-radius: 20px;
            padding: 40px;
            text-align: center;
            transition: transform 0.3s ease;
            animation: fadeInUp 1.5s ease-out;
        }

        .feature:hover {
            transform: translateY(-10px);
        }

        .feature-icon {
            font-size: 4rem;
            margin-bottom: 20px;
        }

        .feature-title {
            font-size: 1.5rem;
            font-weight: 600;
            margin-bottom: 15px;
        }

        .feature-desc {
            font-size: 1.1rem;
            line-height: 1.6;
            opacity: 0.9;
        }

        .steps {
            max-width: 1000px;
            margin: 40px 0;
        }

        .step {
            display: flex;
            align-items: flex-start;
            margin-bottom: 40px;
            animation: fadeInUp 1.5s ease-out;
        }

        .step-number {
            font-size: 3rem;
            font-weight: 700;
            margin-right: 30px;
            min-width: 80px;
            text-align: center;
        }

        .step-content {
            flex: 1;
        }

        .step-title {
            font-size: 1.8rem;
            font-weight: 600;
            margin-bottom: 15px;
        }

        .step-desc {
            font-size: 1.2rem;
            line-height: 1.8;
            opacity: 0.9;
        }

        .tech-stack {
            display: flex;
            flex-wrap: wrap;
            justify-content: center;
            gap: 20px;
            margin: 40px 0;
        }

        .tech-item {
            background: rgba(255, 255, 255, 0.3);
            padding: 15px 30px;
            border-radius: 50px;
            font-size: 1.2rem;
            font-weight: 600;
            animation: fadeInUp 1.5s ease-out;
        }

        .cta-button {
            background: white;
            color: #667eea;
            padding: 20px 50px;
            border-radius: 50px;
            font-size: 1.5rem;
            font-weight: 700;
            text-decoration: none;
            margin-top: 40px;
            display: inline-block;
            transition: all 0.3s ease;
            animation: fadeInUp 2s ease-out;
        }

        .cta-button:hover {
            transform: scale(1.1);
            box-shadow: 0 10px 30px rgba(0,0,0,0.3);
        }

        .highlight {
            color: #fee140;
            font-weight: 700;
        }

        @keyframes fadeInUp {
            from {
                opacity: 0;
                transform: translateY(30px);
            }
            to {
                opacity: 1;
                transform: translateY(0);
            }
        }

        .slide-6 .cta-button {
            background: #667eea;
            color: white;
        }

        .slide-6 h1, .slide-6 h2 {
            color: #333;
        }

        .demo-section {
            max-width: 1000px;
            margin: 40px 0;
            text-align: center;
        }

        .demo-text {
            font-size: 1.3rem;
            line-height: 2;
            margin: 20px 0;
            padding: 20px;
            background: rgba(255,255,255,0.1);
            border-radius: 15px;
            border-left: 5px solid #fee140;
        }

        .nav-dots {
            position: fixed;
            right: 20px;
            top: 50%;
            transform: translateY(-50%);
            z-index: 1000;
        }

        .nav-dot {
            width: 12px;
            height: 12px;
            background: rgba(255,255,255,0.5);
            border-radius: 50%;
            margin: 10px 0;
            cursor: pointer;
            transition: all 0.3s ease;
        }

        .nav-dot:hover, .nav-dot.active {
            background: white;
            transform: scale(1.3);
        }
    </style>
</head>
<body>
    <div class="nav-dots">
        <div class="nav-dot" onclick="scrollToSlide(0)"></div>
        <div class="nav-dot" onclick="scrollToSlide(1)"></div>
        <div class="nav-dot" onclick="scrollToSlide(2)"></div>
        <div class="nav-dot" onclick="scrollToSlide(3)"></div>
        <div class="nav-dot" onclick="scrollToSlide(4)"></div>
        <div class="nav-dot" onclick="scrollToSlide(5)"></div>
    </div>

    <!-- Slide 1: Opening -->
    <div class="slide slide-1">
        <h1>✦ 拾忆 · Shiyi</h1>
        <div class="tagline">把回忆里 那个人，留在身边</div>
        <p class="subtitle">Persona + Relationship Memory + GraphRAG<br>私密 · 温柔 · 可控</p>
    </div>

    <!-- Slide 2: Problem & Solution -->
    <div class="slide slide-2">
        <h2>为什么需要 拾忆？</h2>
        <div class="demo-section">
            <div class="demo-text">
                💭 "我想把和奶奶的聊天记录保存下来...<br>
                📱 "那些珍贵的对话，不想就这样消失...<br>
                🤖 "能不能让AI记住我们的点点滴滴？"
            </div>
            <p class="subtitle" style="margin-top: 30px;">
                拾忆让你把聊天记录、文档、口述素材<br>
                重建为一个可以<span class="highlight">继续对话</span>、<span class="highlight">不断纠偏</span>的角色
            </p>
        </div>
    </div>

    <!-- Slide 3: Core Features -->
    <div class="slide slide-3">
        <h2>核心功能</h2>
        <div class="features">
            <div class="feature">
                <div class="feature-icon">🧠</div>
                <div class="feature-title">智能记忆重构</div>
                <div class="feature-desc">从聊天记录、文档中提取关键信息，构建角色画像</div>
            </div>
            <div class="feature">
                <div class="feature-icon">🔗</div>
                <div class="feature-title">关系图谱</div>
                <div class="feature-desc">GraphRAG技术构建人物关系网络，理解上下文</div>
            </div>
            <div class="feature">
                <div class="feature-icon">💬</div>
                <div class="feature-title">持续对话</div>
                <div class="feature-desc">像真人一样与你交流，记得你们的每一次对话</div>
            </div>
            <div class="feature">
                <div class="feature-icon">✏️</div>
                <div class="feature-title">纠偏学习</div>
                <div class="feature-desc">随时纠正角色的回答，让ta越来越懂你</div>
            </div>
            <div class="feature">
                <div class="feature-icon">🔒</div>
                <div class="feature-title">隐私保护</div>
                <div class="feature-desc">所有数据存储在本地，完全掌控你的回忆</div>
            </div>
            <div class="feature">
                <div class="feature-icon">📊</div>
                <div class="feature-title">多源融合</div>
                <div class="feature-desc">支持微信、QQ、邮件等多种聊天记录导入</div>
            </div>
        </div>
    </div>

    <!-- Slide 4: How to Use -->
    <div class="slide slide-4">
        <h2>如何使用</h2>
        <div class="steps">
            <div class="step">
                <div class="step-number">01</div>
                <div class="step-content">
                    <div class="step-title">创建角色</div>
                    <div class="step-desc">输入对方的名字、关系，上传你们的聊天记录或文档</div>
                </div>
            </div>
            <div class="step">
                <div class="step-number">02</div>
                <div class="step-content">
                    <div class="step-title">AI自动分析</div>
                    <div class="step-desc">系统会自动提取性格特点、说话习惯、重要事件</div>
                </div>
            </div>
            <div class="step">
                <div class="step-number">03</div>
                <div class="step-content">
                    <div class="step-title">开始对话</div>
                    <div class="step-desc">像平时聊天一样，ta会记得你们的点点滴滴</div>
                </div>
            </div>
            <div class="step">
                <div class="step-number">04</div>
                <div class="step-content">
                    <div class="step-title">持续优化</div>
                    <div class="step-desc">如果回答不够准确，告诉ta，ta会学习和改进</div>
                </div>
            </div>
        </div>
    </div>

    <!-- Slide 5: Tech Stack -->
    <div class="slide slide-5">
        <h2>技术架构</h2>
        <p class="subtitle" style="margin-bottom: 40px;">
            基于 <span class="highlight">最新AI技术</span> 构建，确保体验流畅自然
        </p>
        <div class="tech-stack">
            <div class="tech-item">🚀 FastAPI</div>
            <div class="tech-item">⚛️ Next.js 14</div>
            <div class="tech-item">🐘 PostgreSQL</div>
            <div class="tech-item">🔴 Redis</div>
            <div class="tech-item">🕸️ ArangoDB</div>
            <div class="tech-item">🤖 GLM-4.7</div>
            <div class="tech-item">📄 MinerU</div>
            <div class="tech-item">🧩 React Flow</div>
        </div>
        <p class="subtitle" style="margin-top: 30px; font-size: 1.2rem;">
            ✨ 邀请制入驻 · 7天免费试用 · 按需付费
        </p>
    </div>

    <!-- Slide 6: CTA -->
    <div class="slide slide-6">
        <h1>准备好开始了吗？</h1>
        <p class="subtitle" style="margin-bottom: 40px;">
            让拾忆帮你留住那些珍贵的对话<br>
            把回忆里的人，重新带到你身边
        </p>
        <a href="https://shiyi.shubyi.tech" class="cta-button">立即体验</a>
        <p style="margin-top: 30px; opacity: 0.7;">或联系管理员获取邀请码</p>
    </div>

    <script>
        function scrollToSlide(index) {
            const slides = document.querySelectorAll('.slide');
            slides[index].scrollIntoView({ behavior: 'smooth' });
        }

        // Update active dot on scroll
        window.addEventListener('scroll', () => {
            const slides = document.querySelectorAll('.slide');
            const dots = document.querySelectorAll('.nav-dot');

            slides.forEach((slide, index) => {
                const rect = slide.getBoundingClientRect();
                if (rect.top <= window.innerHeight / 2 && rect.bottom >= window.innerHeight / 2) {
                    dots.forEach(dot => dot.classList.remove('active'));
                    dots[index].classList.add('active');
                }
            });
        });
    </script>
</body>
</html>