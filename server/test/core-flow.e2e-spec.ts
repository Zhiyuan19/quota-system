import { Test, TestingModule } from '@nestjs/testing';
import { INestApplication, ValidationPipe } from '@nestjs/common';
import * as request from 'supertest';
import { AppModule } from '../src/app.module';
import { PrismaService } from '../src/modules/prisma/prisma.service';
import { LLM_PROVIDER } from '../src/modules/chat/llm/llm.module';

const mockLLMProvider = {
  async *chat() {
    yield 'Hello';
    yield ', ';
    yield 'World!';
  },
  async chatSync() {
    return '测试标题';
  },
};

describe('Core Business Flow (e2e)', () => {
  let app: INestApplication;
  let prisma: PrismaService;
  let accessToken: string;
  let userId: string;
  let conversationId: string;

  const testUser = {
    username: `testuser_${Date.now()}`,
    password: 'test123456',
    nickname: 'Test User',
  };

  beforeAll(async () => {
    const moduleFixture: TestingModule = await Test.createTestingModule({
      imports: [AppModule],
    })
      .overrideProvider(LLM_PROVIDER)
      .useValue(mockLLMProvider)
      .compile();

    app = moduleFixture.createNestApplication();
    app.setGlobalPrefix('api');
    app.useGlobalPipes(
      new ValidationPipe({
        whitelist: true,
        forbidNonWhitelisted: true,
        transform: true,
      }),
    );

    prisma = app.get(PrismaService);
    await app.init();
  });

  afterAll(async () => {
    if (userId) {
      await prisma.message.deleteMany({
        where: {
          conversationId: {
            in: await prisma.conversation
              .findMany({ where: { userId }, select: { id: true } })
              .then((convs) => convs.map((c) => c.id)),
          },
        },
      });
      await prisma.conversation.deleteMany({ where: { userId } });
      await prisma.userRole.deleteMany({ where: { userId } });
      await prisma.user.delete({ where: { id: userId } }).catch(() => {});
    }
    await app.close();
  });

  describe('Step 1: Authentication Flow', () => {
    it('POST /api/auth/register - should register new user', async () => {
      const res = await request(app.getHttpServer())
        .post('/api/auth/register')
        .send(testUser)
        .expect(201);

      expect(res.body.data).toHaveProperty('accessToken');
      expect(res.body.data).toHaveProperty('refreshToken');
      expect(res.body.data.user).toHaveProperty('id');
      expect(res.body.data.user.username).toBe(testUser.username);

      accessToken = res.body.data.accessToken;
      userId = res.body.data.user.id;
    });

    it('POST /api/auth/register - should reject duplicate username', async () => {
      await request(app.getHttpServer())
        .post('/api/auth/register')
        .send(testUser)
        .expect(409);
    });

    it('POST /api/auth/login - should login with correct credentials', async () => {
      const res = await request(app.getHttpServer())
        .post('/api/auth/login')
        .send({
          username: testUser.username,
          password: testUser.password,
        })
        .expect(201);

      expect(res.body.data).toHaveProperty('accessToken');
      accessToken = res.body.data.accessToken;
    });

    it('POST /api/auth/login - should reject wrong password', async () => {
      await request(app.getHttpServer())
        .post('/api/auth/login')
        .send({
          username: testUser.username,
          password: 'wrongpassword',
        })
        .expect(401);
    });

    it('GET /api/auth/me - should get current user info', async () => {
      const res = await request(app.getHttpServer())
        .get('/api/auth/me')
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(200);

      expect(res.body.data.username).toBe(testUser.username);
    });

    it('GET /api/auth/me - should reject without token', async () => {
      await request(app.getHttpServer()).get('/api/auth/me').expect(401);
    });
  });

  describe('Step 2: Conversation Management', () => {
    it('POST /api/conversations - should create new conversation', async () => {
      const res = await request(app.getHttpServer())
        .post('/api/conversations')
        .set('Authorization', `Bearer ${accessToken}`)
        .send({ title: 'Test Conversation' })
        .expect(201);

      expect(res.body.data).toHaveProperty('id');
      expect(res.body.data.title).toBe('Test Conversation');
      conversationId = res.body.data.id;
    });

    it('GET /api/conversations - should list user conversations', async () => {
      const res = await request(app.getHttpServer())
        .get('/api/conversations')
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(200);

      expect(res.body.data.items).toBeInstanceOf(Array);
      expect(res.body.data.items.length).toBeGreaterThanOrEqual(1);
    });

    it('GET /api/conversations/:id - should get conversation detail', async () => {
      const res = await request(app.getHttpServer())
        .get(`/api/conversations/${conversationId}`)
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(200);

      expect(res.body.data.id).toBe(conversationId);
    });

    it('PATCH /api/conversations/:id - should update conversation title', async () => {
      const res = await request(app.getHttpServer())
        .patch(`/api/conversations/${conversationId}`)
        .set('Authorization', `Bearer ${accessToken}`)
        .send({ title: 'Updated Title' })
        .expect(200);

      expect(res.body.data.title).toBe('Updated Title');
    });
  });

  describe('Step 3: Chat Flow (SSE Streaming)', () => {
    it('POST /api/chat/send - should send message and receive SSE stream', async () => {
      const res = await request(app.getHttpServer())
        .post('/api/chat/send')
        .set('Authorization', `Bearer ${accessToken}`)
        .send({
          conversationId,
          content: 'Hello, AI!',
        })
        .expect(201);

      expect(res.headers['content-type']).toContain('text/event-stream');
      expect(res.text).toContain('data:');
      expect(res.text).toContain('[DONE]');
    });

    it('POST /api/chat/send - should create conversation if not provided', async () => {
      const res = await request(app.getHttpServer())
        .post('/api/chat/send')
        .set('Authorization', `Bearer ${accessToken}`)
        .send({
          content: 'Hello without conversation!',
        })
        .expect(201);

      expect(res.text).toContain('"type":"meta"');
      expect(res.text).toContain('"conversationId"');

      const metaMatch = res.text.match(/"conversationId":"([^"]+)"/);
      if (metaMatch) {
        const newConversationId = metaMatch[1];
        await prisma.message.deleteMany({
          where: { conversationId: newConversationId },
        });
        await prisma.conversation.delete({ where: { id: newConversationId } });
      }
    });

    it('GET /api/conversations/:id/messages - should get message history', async () => {
      const res = await request(app.getHttpServer())
        .get(`/api/conversations/${conversationId}/messages`)
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(200);

      expect(res.body.data.items).toBeInstanceOf(Array);
      expect(res.body.data.items.length).toBeGreaterThanOrEqual(2);

      const userMsg = res.body.data.items.find((m) => m.role === 'user');
      const assistantMsg = res.body.data.items.find(
        (m) => m.role === 'assistant',
      );

      expect(userMsg.content).toBe('Hello, AI!');
      expect(assistantMsg.content).toBe('Hello, World!');
    });

    it('POST /api/chat/regenerate - should regenerate last response', async () => {
      const res = await request(app.getHttpServer())
        .post('/api/chat/regenerate')
        .set('Authorization', `Bearer ${accessToken}`)
        .send({ conversationId })
        .expect(201);

      expect(res.text).toContain('[DONE]');
    });
  });

  describe('Step 4: User Profile Management', () => {
    it('GET /api/users/profile - should get user profile', async () => {
      const res = await request(app.getHttpServer())
        .get('/api/users/profile')
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(200);

      expect(res.body.data.username).toBe(testUser.username);
    });

    it('PATCH /api/users/profile - should update nickname', async () => {
      const res = await request(app.getHttpServer())
        .patch('/api/users/profile')
        .set('Authorization', `Bearer ${accessToken}`)
        .send({ nickname: 'New Nickname' })
        .expect(200);

      expect(res.body.data.nickname).toBe('New Nickname');
    });

    it('PATCH /api/users/password - should update password', async () => {
      await request(app.getHttpServer())
        .patch('/api/users/password')
        .set('Authorization', `Bearer ${accessToken}`)
        .send({
          oldPassword: testUser.password,
          newPassword: 'newpassword123',
        })
        .expect(200);

      const loginRes = await request(app.getHttpServer())
        .post('/api/auth/login')
        .send({
          username: testUser.username,
          password: 'newpassword123',
        })
        .expect(201);

      accessToken = loginRes.body.data.accessToken;
    });
  });

  describe('Step 5: Cleanup - Delete Conversation', () => {
    it('DELETE /api/conversations/:id - should delete conversation', async () => {
      await request(app.getHttpServer())
        .delete(`/api/conversations/${conversationId}`)
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(200);

      await request(app.getHttpServer())
        .get(`/api/conversations/${conversationId}`)
        .set('Authorization', `Bearer ${accessToken}`)
        .expect(404);

      conversationId = null;
    });
  });
});
