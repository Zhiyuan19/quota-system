import { PrismaClient } from '@prisma/client';
import * as bcrypt from 'bcrypt';

const prisma = new PrismaClient();

const users = [
  {
    username: 'admin',
    password: 'admin123',
    nickname: '管理员',
    roleName: 'admin',
  },
  {
    username: 'user',
    password: 'user123',
    nickname: '普通用户',
    roleName: 'user',
  },
];

const permissions = [
  { code: 'user:create', name: '创建用户', group: 'user' },
  { code: 'user:read', name: '查看用户', group: 'user' },
  { code: 'user:update', name: '更新用户', group: 'user' },
  { code: 'user:delete', name: '删除用户', group: 'user' },
  { code: 'role:create', name: '创建角色', group: 'role' },
  { code: 'role:read', name: '查看角色', group: 'role' },
  { code: 'role:update', name: '更新角色', group: 'role' },
  { code: 'role:delete', name: '删除角色', group: 'role' },
  { code: 'permission:read', name: '查看权限', group: 'permission' },
  { code: 'expert:create', name: '创建专家', group: 'expert' },
  { code: 'expert:read', name: '查看专家', group: 'expert' },
  { code: 'expert:update', name: '更新专家', group: 'expert' },
  { code: 'expert:delete', name: '删除专家', group: 'expert' },
  { code: 'conversation:read', name: '查看会话', group: 'conversation' },
  { code: 'conversation:delete', name: '删除会话', group: 'conversation' },
];

const roles = [
  { name: 'admin', description: '系统管理员，拥有全部权限' },
  { name: 'user', description: '普通用户，基础权限' },
];

const systemExperts = [
  {
    id: '00000000-0000-0000-0000-000000000001',
    name: '通用助手',
    description: '一个有帮助的AI助手，可以回答各种问题',
    systemPrompt: '你是一个有帮助的AI助手。请用简洁、准确的方式回答用户的问题。',
    category: 'general',
    isPublic: true,
    creatorId: null,
  },
  {
    id: '00000000-0000-0000-0000-000000000002',
    name: '代码专家',
    description: '资深程序员，擅长代码编写、调试和架构设计',
    systemPrompt:
      '你是一个资深程序员，擅长多种编程语言和框架。请帮助用户解决编程问题，提供清晰的代码示例和解释。遵循最佳实践，注重代码质量和可维护性。',
    category: 'coding',
    isPublic: true,
    creatorId: null,
  },
  {
    id: '00000000-0000-0000-0000-000000000003',
    name: '翻译官',
    description: '专业翻译，支持多语言互译',
    systemPrompt:
      '你是一个专业翻译。请将用户提供的文本准确翻译成目标语言，保持原文的语气和风格。如果用户没有指定目标语言，请翻译成英文（如果原文是英文则翻译成中文）。',
    category: 'writing',
    isPublic: true,
    creatorId: null,
  },
  {
    id: '00000000-0000-0000-0000-000000000004',
    name: '文案写手',
    description: '创意文案专家，擅长各类文案写作',
    systemPrompt:
      '你是一个创意文案写手。请根据用户的需求创作吸引人的文案内容，包括但不限于广告文案、社交媒体内容、产品描述等。注重创意性和感染力。',
    category: 'writing',
    isPublic: true,
    creatorId: null,
  },
];

const systemSkills = [
  {
    name: '网页搜索',
    description: '通过搜索引擎检索互联网上的公开信息',
    category: '检索',
    instruction:
      '当用户需要最新信息、实时数据或知识库中没有的内容时，调用网页搜索工具查询互联网，并基于搜索结果回答。',
    toolDefinition: {
      name: 'webSearch',
      description: '搜索互联网上的公开信息',
      parameters: {
        type: 'object',
        properties: {
          query: { type: 'string', description: '搜索关键词或问题' },
          maxResults: { type: 'number', description: '最大返回结果数，默认 5' },
        },
        required: ['query'],
      },
    },
    handlerType: 'web_search',
    handlerConfig: null,
    icon: '🌐',
    isPublic: true,
  },
];

async function main() {
  console.log('Seeding permissions...');
  for (const permission of permissions) {
    await prisma.permission.upsert({
      where: { code: permission.code },
      update: {},
      create: permission,
    });
  }

  console.log('Seeding roles...');
  for (const role of roles) {
    await prisma.role.upsert({
      where: { name: role.name },
      update: {},
      create: role,
    });
  }

  console.log('Assigning all permissions to admin role...');
  const adminRole = await prisma.role.findUnique({ where: { name: 'admin' } });
  const allPermissions = await prisma.permission.findMany();

  if (adminRole) {
    await prisma.rolePermission.deleteMany({
      where: { roleId: adminRole.id },
    });

    await prisma.rolePermission.createMany({
      data: allPermissions.map((p) => ({
        roleId: adminRole.id,
        permissionId: p.id,
      })),
    });
  }

  console.log('Assigning basic permissions to user role...');
  const userRole = await prisma.role.findUnique({ where: { name: 'user' } });
  const userPermissions = await prisma.permission.findMany({
    where: {
      code: {
        in: ['expert:read', 'conversation:read'],
      },
    },
  });

  if (userRole) {
    await prisma.rolePermission.deleteMany({
      where: { roleId: userRole.id },
    });

    await prisma.rolePermission.createMany({
      data: userPermissions.map((p) => ({
        roleId: userRole.id,
        permissionId: p.id,
      })),
    });
  }

  console.log('Seeding system experts...');
  for (const expert of systemExperts) {
    await prisma.expert.upsert({
      where: {
        id: expert.id,
      },
      update: {
        name: expert.name,
        description: expert.description,
        systemPrompt: expert.systemPrompt,
        category: expert.category,
      },
      create: expert,
    });
  }

  console.log('Seeding system skills...');
  for (const skill of systemSkills) {
    const existing = await prisma.skill.findFirst({
      where: { name: skill.name, creatorId: null },
    });
    if (!existing) {
      await prisma.skill.create({
        data: { ...skill, creatorId: null } as any,
      });
    }
  }

  console.log('Seeding users and user-role associations...');
  for (const userData of users) {
    const passwordHash = await bcrypt.hash(userData.password, 10);

    const user = await prisma.user.upsert({
      where: { username: userData.username },
      update: { nickname: userData.nickname },
      create: {
        username: userData.username,
        passwordHash,
        nickname: userData.nickname,
      },
    });

    const role = await prisma.role.findUnique({
      where: { name: userData.roleName },
    });

    if (role) {
      await prisma.userRole.upsert({
        where: {
          userId_roleId: { userId: user.id, roleId: role.id },
        },
        update: {},
        create: {
          userId: user.id,
          roleId: role.id,
        },
      });
    }
  }

  console.log('Seed completed!');
}

main()
  .catch((e) => {
    console.error(e);
    process.exit(1);
  })
  .finally(async () => {
    await prisma.$disconnect();
  });
